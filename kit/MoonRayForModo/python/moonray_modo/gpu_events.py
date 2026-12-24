# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""What the graphics driver itself says of a program that failed on the card, for Report a Problem.

CUDA says only "error 719, an unspecified launch failure"; NVIDIA's driver writes the reason to Windows' own event log at
that moment (System, source nvlddmkm): "Graphics SM Warp Exception on (GPC 0, TPC 4, SM 1): Out Of Range Address", "Illegal
Instruction Encoding", or a card Windows had to restart. Four reports of 719 from one tester's RTX 4090 (December 2026) could
not say which it was; the log could: "SKEDCHECK05_LOCAL_MEMORY_TOTAL_SIZE failed", a launch without the memory for its
program's stacks (xpu2/interactive/memory_ceiling.h). So the report asks the log, and says whether Windows'
hardware-accelerated GPU scheduling is on, which NVIDIA's drivers of that time fail with in OptiX programs
(https://forums.developer.nvidia.com/t/387608).

Read only, nothing is changed. Of an event only its time, its number and the driver's own words are taken: the event also
holds the computer's name."""
import datetime
import os
import re
import subprocess

DAYS = 7
# The most moments named, the newest first.
MOMENTS = 6
# The driver's words for its own makers, and what they mean to a report's reader.
MEANS = {'SKEDCHECK05_LOCAL_MEMORY_TOTAL_SIZE': "no memory for a program's stacks"}
_SPACE = '{http://schemas.microsoft.com/win/2004/08/events/event}'


def _query(days):
    """The driver's events of the last days as wevtutil gives them ('' where it cannot be asked)."""
    path = "*[System[Provider[@Name='nvlddmkm' or @Name='Display'] and TimeCreated[timediff(@SystemTime) <= %d]]]" % (days * 86400000)
    try:
        done = subprocess.run([os.path.join(os.environ.get('SystemRoot', r'C:\Windows'), 'System32', 'wevtutil.exe'), 'qe', 'System',
                               '/q:' + path, '/f:xml', '/rd:true', '/c:400'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              timeout=8, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    if done.returncode != 0:
        return None
    # wevtutil writes in the console's code page; what is kept of an event is plain ASCII.
    return done.stdout.decode('utf-8', 'replace')


def words(number, texts):
    """An event's own words, short: '' for one that says nothing more than the others of its moment."""
    text = next((t for t in texts if t and not t.startswith('\\Device')), '')
    if number == 4101:
        return 'Windows restarted the display driver'
    if text.startswith('Graphics Exception: ESR'):
        return ''  # the registers of the exceptions named beside it
    found = re.match(r'Graphics SM (?:Warp|Global) Exception on \([^)]*\): (.+)', text)
    if found:
        return found.group(1).strip()
    found = re.match(r'Graphics Exception: (SKEDCHECK\w+)(.*)', text)
    if found:
        return found.group(1) + found.group(2).rstrip()[:60] + (' (%s)' % MEANS[found.group(1)] if found.group(1) in MEANS else '')
    text = re.sub(r'\s+', ' ', re.sub(r'\([^)]*\)', '', text)).strip()
    return ('%d %s' % (number, text)).strip()[:120]


def parsed(xml):
    """[(when (UTC), what)] of wevtutil's events, in its order."""
    import xml.etree.ElementTree as tree
    try:
        root = tree.fromstring('<all>' + re.sub(r'<\?xml[^>]*\?>', '', xml) + '</all>')
    except tree.ParseError:
        return []
    out = []
    for event in root.iter(_SPACE + 'Event'):
        system = event.find(_SPACE + 'System')
        made = system.find(_SPACE + 'TimeCreated') if system is not None else None
        number = system.find(_SPACE + 'EventID') if system is not None else None
        if made is None or number is None:
            continue
        try:
            when = datetime.datetime.strptime(made.get('SystemTime', '')[:19], '%Y-%m-%dT%H:%M:%S')
            code = int((number.text or '0').strip())
        except ValueError:
            continue
        data = event.find(_SPACE + 'EventData')
        texts = [(d.text or '').strip() for d in data.iter(_SPACE + 'Data')] if data is not None else []
        said = words(code, texts)
        if said:
            out.append((when, said))
    return out


def summary(events, most=MOMENTS, offset=None):
    """The events by moment, the newest first: "2026-12-21 21:59:57 Out Of Range Address (10), Multiple Warp Errors (10)".
    Events within ten seconds are one moment: a card's restart follows what caused it. offset: local time less UTC."""
    if offset is None:
        offset = datetime.datetime.now() - datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    moments = []
    for when, said in sorted(events, key=lambda e: e[0]):
        if not moments or (when - moments[-1][1]).total_seconds() > 10:
            moments.append([when, when, {}])
        moments[-1][1] = when
        moments[-1][2][said] = moments[-1][2].get(said, 0) + 1
    lines = []
    for first, _, counts in reversed(moments[-most:]):
        local = first + datetime.timedelta(seconds=round(offset.total_seconds()))
        # The reason first, then what followed from it, then what only has a number.
        order = sorted(counts, key=lambda said: (3 if said[:1].isdigit() else 2 if said.startswith('Windows') else 1 if said.startswith('Multiple') else 0, said))
        lines.append('%s %s' % (local.strftime('%Y-%m-%d %H:%M:%S'),
                                ', '.join(said + (' (%d)' % counts[said] if counts[said] > 1 else '') for said in order)))
    if len(moments) > most:
        lines.append('and %d earlier' % (len(moments) - most))
    return '; '.join(lines)


def driver_errors(days=DAYS):
    """What the driver wrote of the card's failures in the last days, in one line; '' where the log cannot be asked."""
    xml = _query(days)
    if xml is None:
        return ''
    return summary(parsed(xml)) or 'none in the last %d days' % days


def scheduling():
    """Whether Windows' hardware-accelerated GPU scheduling (HAGS) is on for the NVIDIA card: 'on', 'off', or '' where
    Windows cannot say (before Windows 10 2004)."""
    try:
        import ctypes
        from ctypes import wintypes

        class Adapter(ctypes.Structure):
            _fields_ = [('handle', wintypes.UINT), ('luid_low', wintypes.DWORD), ('luid_high', wintypes.LONG), ('sources', wintypes.ULONG),
                        ('precise', wintypes.BOOL)]

        class Enumerate(ctypes.Structure):
            _fields_ = [('count', wintypes.ULONG), ('adapters', ctypes.POINTER(Adapter))]

        class Query(ctypes.Structure):
            _fields_ = [('handle', wintypes.UINT), ('kind', ctypes.c_int), ('data', ctypes.c_void_p), ('size', wintypes.UINT)]

        class Close(ctypes.Structure):
            _fields_ = [('handle', wintypes.UINT)]
        gdi = ctypes.windll.gdi32
        asked = Enumerate(0, None)
        if gdi.D3DKMTEnumAdapters2(ctypes.byref(asked)) != 0 or not asked.count:
            return ''
        held = (Adapter * asked.count)()
        asked.adapters = ctypes.cast(held, ctypes.POINTER(Adapter))
        if gdi.D3DKMTEnumAdapters2(ctypes.byref(asked)) != 0:
            return ''
        found = ''
        for k in range(asked.count):
            names = (ctypes.c_wchar * (4 * 260))()  # KMTQAITYPE_ADAPTERREGISTRYINFO: four names of 260 letters
            one = Query(held[k].handle, 8, ctypes.cast(names, ctypes.c_void_p), ctypes.sizeof(names))
            named = gdi.D3DKMTQueryAdapterInfo(ctypes.byref(one)) == 0 and 'nvidia' in ''.join(names[:260]).lower()
            caps = wintypes.UINT(0)  # KMTQAITYPE_WDDM_2_7_CAPS: bit 0 supported, bit 1 on
            two = Query(held[k].handle, 70, ctypes.cast(ctypes.byref(caps), ctypes.c_void_p), ctypes.sizeof(caps))
            if named and not found and gdi.D3DKMTQueryAdapterInfo(ctypes.byref(two)) == 0:
                found = 'on' if caps.value & 2 else 'off'
            gdi.D3DKMTCloseAdapter(ctypes.byref(Close(held[k].handle)))
        return found
    except Exception:
        return ''


def rows():
    """The report's rows on the card's own failures, as (label, value) pairs."""
    return [(label, value) for label, value in (('Hardware-accelerated GPU scheduling', scheduling()),
                                                ("The graphics driver's own errors", driver_errors())) if value]
