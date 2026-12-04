# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Soak suite 'session', outside Modo: launches tools/soak/suite_session.py in a test Modo (tools/launch_gui_probe.py,
through tools/probe_gui_soak.py, MOONRAY_SOAK_SUITE=session), samples the memory, CPU and graphics memory of the test's processes every few
seconds, and writes report.json and index.html with memory over time and a verdict.

    python tools/soak/watch_session.py [--minutes 10] [--engines "moonray xpu2 moonlightipr"] [--show]

Processes watched: modo.exe (the one this launches) and every process under it, grouped as moonray.exe, moonray_xpu2.exe
(kit native.py / persistent.py), moonlightipr_session.exe (moonlightipr_session.py EXECUTABLE) and other helpers.
Rules: Modo must be closed before it starts (it refuses otherwise); should the system's free memory fall under
--min-free-gb (6), only this test's processes are stopped. Verdicts:
  leak   a phase's memory rising steadily (least-squares slope over the phase after its first fifth above
         --leak-mb-per-min, and a rise of --leak-min-mb at least), per group, and handle counts likewise;
  crash  Modo gone before the probe's 'quit' line, or ending with a Windows exception code; an engine ending with one;
         Modo's Application Error events and %LOCALAPPDATA%\\CrashDumps files since the start;
  hang   no progress line (the probe's heartbeat is every 5 s) for --hang-seconds (300); Modo's windows then are recorded,
         a save prompt among them shown by its title.
Out: --out (test-results/soak/session): samples.jsonl, report.json (the verdict), index.html, and the probe's own files
(progress.jsonl, probe.json, terminal.txt)."""
import argparse
import ctypes
import ctypes.wintypes as wt
import datetime
import glob
import html
import json
import os
import pathlib
import subprocess
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[2]
GROUPS = {'modo.exe': 'modo', 'moonray.exe': 'moonray', 'moonray_xpu2.exe': 'moonray_xpu2',
          'moonlightipr_session.exe': 'moonlightipr_session'}
GROUP_ORDER = ('modo', 'moonray', 'moonray_xpu2', 'moonlightipr_session', 'helpers')
STILL_ACTIVE = 259

kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
psapi = ctypes.WinDLL('psapi', use_last_error=True)
user32 = ctypes.WinDLL('user32', use_last_error=True)
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
PROCESS_VM_READ = 0x0010
SYNCHRONIZE = 0x00100000
TH32CS_SNAPPROCESS = 0x2


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [('dwSize', wt.DWORD), ('cntUsage', wt.DWORD), ('th32ProcessID', wt.DWORD), ('th32DefaultHeapID', ctypes.c_size_t),
                ('th32ModuleID', wt.DWORD), ('cntThreads', wt.DWORD), ('th32ParentProcessID', wt.DWORD),
                ('pcPriClassBase', ctypes.c_long), ('dwFlags', wt.DWORD), ('szExeFile', ctypes.c_wchar * 260)]


class MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [('dwLength', wt.DWORD), ('dwMemoryLoad', wt.DWORD), ('ullTotalPhys', ctypes.c_ulonglong),
                ('ullAvailPhys', ctypes.c_ulonglong), ('ullTotalPageFile', ctypes.c_ulonglong), ('ullAvailPageFile', ctypes.c_ulonglong),
                ('ullTotalVirtual', ctypes.c_ulonglong), ('ullAvailVirtual', ctypes.c_ulonglong), ('ullAvailExtendedVirtual', ctypes.c_ulonglong)]


class PROCESS_MEMORY_COUNTERS_EX(ctypes.Structure):
    _fields_ = [('cb', wt.DWORD), ('PageFaultCount', wt.DWORD), ('PeakWorkingSetSize', ctypes.c_size_t),
                ('WorkingSetSize', ctypes.c_size_t), ('QuotaPeakPagedPoolUsage', ctypes.c_size_t),
                ('QuotaPagedPoolUsage', ctypes.c_size_t), ('QuotaPeakNonPagedPoolUsage', ctypes.c_size_t),
                ('QuotaNonPagedPoolUsage', ctypes.c_size_t), ('PagefileUsage', ctypes.c_size_t), ('PeakPagefileUsage', ctypes.c_size_t),
                ('PrivateUsage', ctypes.c_size_t)]


kernel32.CreateToolhelp32Snapshot.restype = wt.HANDLE
kernel32.CreateToolhelp32Snapshot.argtypes = [wt.DWORD, wt.DWORD]
kernel32.Process32FirstW.argtypes = kernel32.Process32NextW.argtypes = [wt.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
kernel32.CloseHandle.argtypes = [wt.HANDLE]
kernel32.OpenProcess.restype = wt.HANDLE
kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
kernel32.GetExitCodeProcess.argtypes = [wt.HANDLE, ctypes.POINTER(wt.DWORD)]
kernel32.GetProcessTimes.argtypes = [wt.HANDLE] + [ctypes.POINTER(wt.FILETIME)] * 4
kernel32.GetProcessHandleCount.argtypes = [wt.HANDLE, ctypes.POINTER(wt.DWORD)]
psapi.GetProcessMemoryInfo.argtypes = [wt.HANDLE, ctypes.POINTER(PROCESS_MEMORY_COUNTERS_EX), wt.DWORD]
user32.GetGuiResources.argtypes = [wt.HANDLE, wt.DWORD]
user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
user32.IsWindowVisible.argtypes = [wt.HWND]
user32.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
WNDENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)


def processes():
    """{pid: (name, parent pid)} of every process now."""
    found = {}
    snap = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not snap or snap == wt.HANDLE(-1).value:
        return found
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(entry)
        ok = kernel32.Process32FirstW(snap, ctypes.byref(entry))
        while ok:
            found[entry.th32ProcessID] = (entry.szExeFile.lower(), entry.th32ParentProcessID)
            ok = kernel32.Process32NextW(snap, ctypes.byref(entry))
    finally:
        kernel32.CloseHandle(snap)
    return found


def free_ram_gb():
    status = MEMORYSTATUSEX()
    status.dwLength = ctypes.sizeof(status)
    kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
    return status.ullAvailPhys / 2 ** 30, status.ullTotalPhys / 2 ** 30


class Watched:
    """A process of the test's, a handle held from when it was first seen: its exit code readable after it ends."""

    def __init__(self, pid, name):
        self.pid, self.name, self.group = pid, name, GROUPS.get(name, 'helpers')
        self.handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_VM_READ | SYNCHRONIZE, False, pid)
        self.last_cpu = None
        self.exit_code = None
        self.first_seen = time.time()

    def alive(self):
        if not self.handle:
            return False
        code = wt.DWORD()
        kernel32.GetExitCodeProcess(self.handle, ctypes.byref(code))
        if code.value != STILL_ACTIVE:
            self.exit_code = code.value
            return False
        return True

    def sample(self, now):
        counters = PROCESS_MEMORY_COUNTERS_EX()
        counters.cb = ctypes.sizeof(counters)
        psapi.GetProcessMemoryInfo(self.handle, ctypes.byref(counters), counters.cb)
        times = [wt.FILETIME() for _ in range(4)]
        kernel32.GetProcessTimes(self.handle, *[ctypes.byref(t) for t in times])
        cpu = sum((t.dwHighDateTime << 32 | t.dwLowDateTime) for t in times[2:]) / 1e7
        share = None
        if self.last_cpu is not None and now > self.last_cpu[1]:
            share = (cpu - self.last_cpu[0]) / (now - self.last_cpu[1]) / (os.cpu_count() or 1) * 100
        self.last_cpu = (cpu, now)
        handles = wt.DWORD()
        kernel32.GetProcessHandleCount(self.handle, ctypes.byref(handles))
        return {'pid': self.pid, 'name': self.name, 'private_mb': counters.PrivateUsage / 2 ** 20,
                'working_mb': counters.WorkingSetSize / 2 ** 20, 'cpu_pct': share, 'handles': handles.value,
                'gdi': user32.GetGuiResources(self.handle, 0)}


def gpu_memory():
    """nvidia-smi's used memory per process (often [N/A] under Windows' WDDM: then only the card's total is known)."""
    out = {'per_pid': {}, 'used_mb': None, 'total_mb': None}
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    try:
        r = subprocess.run(['nvidia-smi', '--query-gpu=memory.used,memory.total', '--format=csv,noheader,nounits'],
                           capture_output=True, text=True, timeout=10, creationflags=flags)
        rows = [[v.strip() for v in row.split(',')] for row in r.stdout.strip().splitlines() if row.strip()]
        out['used_mb'] = sum(float(row[0]) for row in rows)
        out['total_mb'] = sum(float(row[1]) for row in rows)
        r = subprocess.run(['nvidia-smi', '--query-compute-apps=pid,used_memory', '--format=csv,noheader,nounits'],
                           capture_output=True, text=True, timeout=10, creationflags=flags)
        for row in r.stdout.strip().splitlines():
            parts = [v.strip() for v in row.split(',')]
            if len(parts) == 2 and parts[1].replace('.', '').isdigit():
                out['per_pid'][int(parts[0])] = out['per_pid'].get(int(parts[0]), 0) + float(parts[1])
    except (OSError, subprocess.TimeoutExpired, ValueError, IndexError):
        pass
    return out


def windows_of(pid):
    """Modo's visible top-level windows (a save prompt among them while scene.close waits on it)."""
    found = []

    def each(hwnd, _):
        owner = wt.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid and user32.IsWindowVisible(hwnd):
            title = ctypes.create_unicode_buffer(512)
            user32.GetWindowTextW(hwnd, title, 512)
            kind = ctypes.create_unicode_buffer(256)
            user32.GetClassNameW(hwnd, kind, 256)
            found.append({'hwnd': hwnd, 'title': title.value, 'class': kind.value})
        return True
    user32.EnumWindows(WNDENUMPROC(each), 0)
    return found


def stop(pids, why, events):
    """Only this test's processes: never another Modo or renderer of the user's."""
    for pid in pids:
        subprocess.run(['taskkill', '/PID', str(pid), '/T', '/F'], capture_output=True,
                       creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    events.append({'t': time.time(), 'kind': 'stopped', 'why': why, 'pids': sorted(pids)})


def application_errors(since):
    """Windows' Application log: Application Error events for modo.exe or the engines since the start."""
    started = datetime.datetime.fromtimestamp(since, datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%S')
    query = "*[System[Provider[@Name='Application Error'] and TimeCreated[@SystemTime>='%s']]]" % started
    try:
        r = subprocess.run(['wevtutil', 'qe', 'Application', '/q:' + query, '/f:text', '/c:20', '/rd:true'],
                           capture_output=True, text=True, timeout=30, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except (OSError, subprocess.TimeoutExpired):
        return []
    events = [e.strip() for e in r.stdout.split('Event[') if e.strip()]
    names = tuple(GROUPS)
    return [e[:1500] for e in events if any(n in e.lower() for n in names)]


def crash_dumps(since):
    folder = pathlib.Path(os.environ.get('LOCALAPPDATA', '')) / 'CrashDumps'
    return [str(p) for p in folder.glob('*.dmp') if p.stat().st_mtime >= since and
            any(p.name.lower().startswith(n) for n in GROUPS)] if folder.is_dir() else []


def read_progress(path, offset):
    lines = []
    if path.is_file():
        with path.open('r', encoding='utf-8', errors='replace') as f:
            f.seek(offset)
            for raw in f:
                if not raw.endswith('\n'):
                    break
                offset += len(raw.encode('utf-8'))
                try:
                    lines.append(json.loads(raw))
                except ValueError:
                    pass
    return lines, offset


def slope(points):
    """Least squares: MB per minute over (seconds, MB) points."""
    n = len(points)
    if n < 4:
        return None
    mx = sum(p[0] for p in points) / n
    my = sum(p[1] for p in points) / n
    den = sum((p[0] - mx) ** 2 for p in points)
    return None if den == 0 else sum((p[0] - mx) * (p[1] - my) for p in points) / den * 60


def judge_leaks(samples, phases, args):
    found = []
    for phase in phases:
        if phase.get('end') is None or phase['name'] in ('setup', 'quit'):
            continue
        rows = [s for s in samples if phase['start'] <= s['t'] <= phase['end']]
        rows = rows[len(rows) // 5:]
        for group in GROUP_ORDER:
            for key, limit, rise in (('private_mb', args.leak_mb_per_min, args.leak_min_mb), ('handles', args.leak_handles_per_min, 200)):
                points = [(s['t'], s['groups'][group][key]) for s in rows if group in s['groups']]
                k = slope(points)
                if k is None:
                    continue
                q = max(1, len(points) // 4)
                grew = sum(p[1] for p in points[-q:]) / q - sum(p[1] for p in points[:q]) / q
                entry = {'phase': phase['name'], 'group': group, 'measure': key, 'per_min': round(k, 2), 'rise': round(grew, 1),
                         'leak': k > limit and grew > rise}
                phase.setdefault('trends', []).append(entry)
                if entry['leak']:
                    found.append(entry)
    return found


def chart(samples, phases, series, title, unit):
    """An inline SVG line chart: series = [(label, colour variable, function(sample) -> value or None)]."""
    width, height, left, bottom = 960, 260, 56, 28
    if not samples:
        return '<p>No samples.</p>'
    t0, t1 = samples[0]['t'], max(samples[-1]['t'], samples[0]['t'] + 1)
    values = [f(s) for _, _, f in series for s in samples]
    values = [v for v in values if v is not None]
    top = max(values or [1]) * 1.08 or 1
    x = lambda t: left + (t - t0) / (t1 - t0) * (width - left - 10)
    y = lambda v: height - bottom - v / top * (height - bottom - 10)
    parts = ['<svg viewBox="0 0 %d %d" role="img" aria-label="%s">' % (width, height, html.escape(title))]
    for i, phase in enumerate(phases):
        a, b = x(max(phase['start'], t0)), x(min(phase.get('end') or t1, t1))
        parts.append('<rect x="%.1f" y="0" width="%.1f" height="%d" class="band%d"/>' % (a, max(b - a, 0), height - bottom, i % 2))
        parts.append('<text x="%.1f" y="12" class="lab">%s</text>' % (a + 3, html.escape(phase['name'])))
    for k in range(5):
        v = top * k / 4
        parts.append('<line x1="%d" x2="%d" y1="%.1f" y2="%.1f" class="grid"/><text x="4" y="%.1f" class="lab">%.0f %s</text>'
                     % (left, width - 10, y(v), y(v), y(v) + 4, v, unit))
    parts.append('<text x="%d" y="%d" class="lab">%.0f min</text>' % (width - 60, height - 8, (t1 - t0) / 60))
    for label, colour, f in series:
        pts = ['%.1f,%.1f' % (x(s['t']), y(f(s))) for s in samples if f(s) is not None]
        if pts:
            parts.append('<polyline fill="none" stroke="var(%s)" stroke-width="1.6" points="%s"><title>%s</title></polyline>'
                         % (colour, ' '.join(pts), html.escape(label)))
    parts.append('</svg>')
    legend = ''.join('<span class="key"><i style="background:var(%s)"></i>%s</span>' % (c, html.escape(l)) for l, c, _ in series)
    return '<h3>%s</h3>%s<div class="legend">%s</div>' % (html.escape(title), ''.join(parts), legend)


def write_html(out, report, samples):
    phases = report['phases']
    group = lambda g, key: (lambda s: s['groups'][g][key] if g in s['groups'] else None)
    colours = {'modo': '--c1', 'moonray': '--c2', 'moonray_xpu2': '--c3', 'moonlightipr_session': '--c4', 'helpers': '--c5'}
    charts = [
        chart(samples, phases, [(g, colours[g], group(g, 'private_mb')) for g in GROUP_ORDER], 'Private memory by process', 'MB'),
        chart(samples, phases, [('free RAM', '--c2', lambda s: s['free_gb'] * 1024), ('GPU used', '--c3', lambda s: s.get('gpu_used_mb'))],
              'System free RAM and graphics memory used', 'MB'),
        chart(samples, phases, [(g, colours[g], group(g, 'cpu_pct')) for g in GROUP_ORDER], 'CPU by process (% of all cores)', '%'),
        chart(samples, phases, [(g, colours[g], group(g, 'handles')) for g in GROUP_ORDER], 'Handles by process', ''),
    ]
    verdict = report['verdict']
    rows = ''.join('<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>' % (html.escape(p['name']), p.get('steps', ''),
                   p.get('errors', 0), p.get('stalls', 0)) for p in phases)
    events = ''.join('<li><code>%s</code></li>' % html.escape(json.dumps(e, default=str)[:600]) for e in report['events'])
    closes = html.escape(json.dumps(report.get('close'), indent=1, default=str))
    page = """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Session Soak</title><style>
:root{--bg:#fbfbf9;--fg:#1d1d1b;--muted:#6b6b66;--band:#00000008;--grid:#00000018;--bad:#b3261e;--good:#1e7a3b;
--c1:#3b6fb6;--c2:#2e8b57;--c3:#c2571a;--c4:#8a4fb3;--c5:#888}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#17181a;--fg:#e8e8e4;--muted:#9a9a94;--band:#ffffff0a;
--grid:#ffffff20;--bad:#f2b8b5;--good:#8fd19e;--c1:#7aa7e6;--c2:#6cc58f;--c3:#f0a070;--c4:#c39be0;--c5:#aaa}}
:root[data-theme="dark"]{--bg:#17181a;--fg:#e8e8e4;--muted:#9a9a94;--band:#ffffff0a;--grid:#ffffff20;--bad:#f2b8b5;--good:#8fd19e;
--c1:#7aa7e6;--c2:#6cc58f;--c3:#f0a070;--c4:#c39be0;--c5:#aaa}
body{background:var(--bg);color:var(--fg);font:14px/1.45 system-ui,sans-serif;margin:0 auto;max-width:1000px;padding:16px}
svg{width:100%%;height:auto}.band0{fill:var(--band)}.band1{fill:transparent}.grid{stroke:var(--grid)}
.lab{fill:var(--muted);font-size:11px}.legend{display:flex;gap:14px;flex-wrap:wrap;color:var(--muted)}
.key i{display:inline-block;width:12px;height:3px;margin-right:5px;vertical-align:middle}
.bad{color:var(--bad)}.good{color:var(--good)}table{border-collapse:collapse}td,th{padding:3px 10px;border-bottom:1px solid var(--grid)}
pre,code{font-size:12px;white-space:pre-wrap;word-break:break-all}</style></head><body>
<h1>Session soak</h1><p class="%s"><b>%s</b></p><p>%s</p>
<table><tr><th>Phase</th><th>Steps</th><th>Errors</th><th>Stalls</th></tr>%s</table>%s
<h3>Close path (save prompt)</h3><pre>%s</pre><h3>Events</h3><ul>%s</ul></body></html>""" % (
        'good' if verdict['ok'] else 'bad', html.escape(verdict['summary']), html.escape(' '.join(verdict['notes'])),
        rows, ''.join(charts), closes, events)
    (out / 'index.html').write_text(page, encoding='utf-8')


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--minutes', type=float, default=float(os.environ.get('MOONRAY_SOAK_MINUTES', '10')), help='per engine')
    parser.add_argument('--engines', default=os.environ.get('MOONRAY_SOAK_ENGINES', 'moonray xpu2 moonlightipr'))
    parser.add_argument('--interval', type=float, default=5.0)
    parser.add_argument('--hang-seconds', type=float, default=300.0)
    parser.add_argument('--min-free-gb', type=float, default=6.0)
    parser.add_argument('--leak-mb-per-min', type=float, default=20.0)
    parser.add_argument('--leak-min-mb', type=float, default=300.0)
    parser.add_argument('--leak-handles-per-min', type=float, default=60.0)
    parser.add_argument('--save-answers', default=os.environ.get('MOONRAY_SOAK_SAVE_ANSWERS', 'save,discard'),
                        help="the prompt's answers, second scene then first: save, discard, cancel or manual")
    parser.add_argument('--close-rt', choices=('on', 'off'), default='on')
    parser.add_argument('--close-engine', default='xpu2')
    parser.add_argument('--show', action='store_true', help='Modo in front (needed to answer the prompt by hand)')
    parser.add_argument('--out', type=pathlib.Path, default=ROOT / 'test-results/soak/session')
    parser.add_argument('--profile', default='soak-session')
    args = parser.parse_args()

    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    running = [pid for pid, (name, _) in processes().items() if name == 'modo.exe']
    if running:
        raise SystemExit('Modo is running (PID %s): close it before the soak.' % ', '.join(map(str, running)))
    free, total = free_ram_gb()
    if free < args.min_free_gb + 2:
        raise SystemExit('Only %.1f GB of RAM free: not starting.' % free)
    for name in ('progress.jsonl', 'samples.jsonl', 'report.json', 'probe.json'):
        if (out / name).exists():
            (out / name).unlink()

    env = dict(os.environ, MOONRAY_SOAK_OUT=str(out), MOONRAY_SOAK_MINUTES=str(args.minutes), MOONRAY_SOAK_ENGINES=args.engines,
               MOONRAY_SOAK_SAVE_ANSWERS=args.save_answers, MOONRAY_SOAK_CLOSE_RT=args.close_rt,
               MOONRAY_SOAK_CLOSE_ENGINE=args.close_engine, MOONRAY_SOAK_SUITE='session')
    engines = args.engines.split()
    timeout = int(args.minutes * 60 * len(engines) * 1.5 + 1800)
    began = time.time()
    command = [sys.executable, str(ROOT / 'tools/launch_gui_probe.py'), 'probe_gui_soak.py', '--profile', args.profile,
               '--wait', '--timeout', str(timeout)] + (['--show'] if args.show else [])
    launcher = subprocess.Popen(command, cwd=str(ROOT), env=env)
    pid_file = ROOT / 'test-results/gui-process.txt'
    modo_pid = None
    while modo_pid is None and launcher.poll() is None and time.time() - began < 300:
        if pid_file.is_file() and pid_file.stat().st_mtime >= began - 1:
            modo_pid = int(pid_file.read_text().strip())
        else:
            time.sleep(1)
    events, samples, watched, phases = [], [], {}, []
    report = {'suite': 'session', 'started': began, 'modo_pid': modo_pid, 'args': {k: str(v) for k, v in vars(args).items()},
              'events': events, 'phases': phases, 'total_ram_gb': round(total, 1)}
    progress_path, offset = out / 'progress.jsonl', 0
    last_line, quit_seen, stopped_for, close = time.time(), False, None, {}
    step_counts = {}
    if modo_pid is None:
        events.append({'t': time.time(), 'kind': 'no modo', 'launcher_exit': launcher.poll()})
    else:
        modo = watched[modo_pid] = Watched(modo_pid, 'modo.exe')
        with (out / 'samples.jsonl').open('w', encoding='utf-8') as sample_file:
            while True:
                now = time.time()
                # The test's processes: Modo and every process under it (a renderer outliving Modo stays watched).
                table = processes()
                for pid, (name, parent) in table.items():
                    if pid not in watched and (parent in watched and watched[parent].alive() or parent == modo_pid):
                        watched[pid] = Watched(pid, name)
                        events.append({'t': now, 'kind': 'started', 'pid': pid, 'name': name})
                gpu = gpu_memory()
                sample = {'t': now - began, 'free_gb': free_ram_gb()[0], 'gpu_used_mb': gpu['used_mb'], 'groups': {}, 'procs': []}
                for w in list(watched.values()):
                    if w.exit_code is not None:
                        continue
                    if not w.alive():
                        # A process gone before its exit code could be read (already reaped) leaves None: ended, code unknown.
                        code = w.exit_code
                        crashed = code is not None and code >= 0xC0000000
                        events.append({'t': now, 'kind': 'crash' if crashed else 'ended', 'pid': w.pid, 'name': w.name,
                                       'exit_code': ('0x%08X' % code) if code is not None else 'unknown',
                                       'phase': phases[-1]['name'] if phases else None})
                        continue
                    row = w.sample(now)
                    row['gpu_mb'] = gpu['per_pid'].get(w.pid)
                    sample['procs'].append(row)
                    g = sample['groups'].setdefault(w.group, {'private_mb': 0.0, 'working_mb': 0.0, 'cpu_pct': 0.0, 'handles': 0, 'gpu_mb': 0.0})
                    for key in ('private_mb', 'working_mb', 'cpu_pct', 'handles', 'gpu_mb'):
                        g[key] += row.get(key) or 0
                sample_file.write(json.dumps(sample) + '\n')
                sample_file.flush()
                samples.append(sample)
                # The probe's lines.
                lines, offset = read_progress(progress_path, offset)
                for entry in lines:
                    last_line = now
                    t = entry.get('wall', now) - began
                    kind = entry.get('kind')
                    if kind in ('phase', 'begin'):
                        if phases:
                            phases[-1]['end'] = t
                        phases.append({'name': entry.get('phase') or kind, 'engine': entry.get('engine'), 'start': t, 'end': None})
                    elif kind == 'step':
                        c = step_counts.setdefault(entry.get('phase'), {'steps': 0, 'errors': 0, 'stalls': 0})
                        c['steps'] += 1
                        c['errors'] += 1 if entry.get('error') else 0
                        c['stalls'] += 1 if entry.get('stall') else 0
                    elif kind == 'exception':
                        step_counts.setdefault(entry.get('phase'), {'steps': 0, 'errors': 0, 'stalls': 0})['errors'] += 1
                        events.append({'t': now, 'kind': 'exception', 'where': entry.get('where'), 'error': entry.get('error', '')[-400:]})
                    elif kind in ('close_step', 'dialog'):
                        close.setdefault('lines', []).append(entry)
                    elif kind == 'quit':
                        quit_seen = True
                if not modo.alive():
                    break
                if sample['free_gb'] < args.min_free_gb:
                    stopped_for = 'free RAM %.1f GB < %.1f GB' % (sample['free_gb'], args.min_free_gb)
                    stop([w.pid for w in watched.values() if w.alive()], stopped_for, events)
                    break
                if now - last_line > args.hang_seconds:
                    stopped_for = 'hang: no progress line for %d s' % (now - last_line)
                    shown = windows_of(modo_pid)
                    events.append({'t': now, 'kind': 'hang', 'phase': phases[-1]['name'] if phases else None, 'windows': shown,
                                   'last_line_age': round(now - last_line)})
                    close['windows_at_hang'] = shown
                    stop([w.pid for w in watched.values() if w.alive()], stopped_for, events)
                    break
                # A prompt shown long (the probe's heartbeat stopped under it): its windows noted once a minute.
                if now - last_line > 30 and int(now - last_line) % 60 < args.interval:
                    events.append({'t': now, 'kind': 'quiet', 'seconds': round(now - last_line), 'windows': windows_of(modo_pid)})
                time.sleep(max(0.5, args.interval - (time.time() - now)))
        try:
            launcher.wait(timeout=60)
        except subprocess.TimeoutExpired:
            launcher.kill()
        # Renderers left running after Modo: the test's own, stopped.
        left = [w.pid for w in watched.values() if w.pid != modo_pid and w.alive()]
        if left:
            time.sleep(15)
            left = [pid for pid in left if watched[pid].alive()]
            if left:
                stop(left, 'outlived Modo', events)
    if phases and phases[-1]['end'] is None:
        phases[-1]['end'] = (samples[-1]['t'] if samples else 0)
    for p in phases:
        p.update(step_counts.get(p['name'], {}))
    leaks = judge_leaks(samples, phases, args)
    app_errors, dumps = application_errors(began), crash_dumps(began)
    modo_exit = watched[modo_pid].exit_code if modo_pid in watched else None
    crashes = [e for e in events if e['kind'] == 'crash']
    probe = {}
    if (out / 'probe.json').is_file():
        try:
            probe = json.loads((out / 'probe.json').read_text(encoding='utf-8'))
        except ValueError:
            pass
    notes = []
    if modo_exit is not None and not quit_seen and not stopped_for:
        notes.append('Modo ended (0x%08X) before the probe quit.' % modo_exit)
    if crashes:
        notes.append('Crashed: %s.' % ', '.join('%s %s in %s' % (e['name'], e['exit_code'], e.get('phase')) for e in crashes))
    if app_errors:
        notes.append('%d Application Error event(s).' % len(app_errors))
    if dumps:
        notes.append('Crash dumps: %s.' % ', '.join(dumps))
    if stopped_for:
        notes.append('Stopped: %s.' % stopped_for)
    if leaks:
        notes.append('Leaks: %s.' % ', '.join('%s %s in %s (%+.1f/min, %+.0f)' % (l['group'], l['measure'], l['phase'], l['per_min'], l['rise'])
                                              for l in leaks))
    closes = (probe.get('close') or {}).get('closes', [])
    for c in closes:
        notes.append('Closing %s (answer %s): %s.' % (pathlib.Path(c['scene']).name, c['answer'],
                     'saved' if c.get('saved') else 'not saved' if c.get('returned') is not None else 'never returned'))
    if any(c.get('answer') == 'save' and c.get('returned') and not c.get('saved') for c in closes):
        notes.append('Save was answered but the file did not change: the reported bug.')
    crashed = bool(crashes or app_errors or dumps or (modo_exit is not None and not quit_seen and not stopped_for)
                   or (modo_exit is not None and modo_exit >= 0xC0000000))
    hung = bool(stopped_for and stopped_for.startswith('hang'))
    ok = not (crashed or hung or leaks or stopped_for or probe.get('errors'))
    summary = 'PASS' if ok else 'FAIL: ' + ', '.join(n for n, v in (('crash', crashed), ('hang', hung), ('leak', bool(leaks)),
                                                                  ('stopped', bool(stopped_for and not hung)),
                                                                  ('probe errors', bool(probe.get('errors')))) if v)
    report.update({'verdict': {'ok': ok, 'summary': summary, 'crash': crashed, 'hang': hung, 'leaks': leaks, 'notes': notes},
                   'modo_exit': None if modo_exit is None else '0x%08X' % modo_exit, 'quit_seen': quit_seen,
                   'application_errors': app_errors, 'crash_dumps': dumps, 'close': dict(close, probe=probe.get('close')),
                   'probe_errors': probe.get('errors'), 'probe_dialogs': probe.get('dialogs'), 'samples': len(samples)})
    (out / 'report.json').write_text(json.dumps(report, indent=1, default=str), encoding='utf-8')
    write_html(out, report, samples)
    print(summary)
    for n in notes:
        print(' ', n)
    print('Report:', out / 'index.html')
    raise SystemExit(0 if ok else 1)


if __name__ == '__main__':
    main()
