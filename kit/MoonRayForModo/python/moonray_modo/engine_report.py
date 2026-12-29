# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Engine reports: what went wrong with a render, sent to the plugin's issue tracker on GitHub (the user, 2026-12-14:
"an engine report module that will send the render log/terminal logs and the reason for the render failure. it should
go to issues tracker in the repo").

A report holds the reason the render failed (or XPU2 left the scene to MoonRay XPU), what the artist says they were
doing, the setup (the plugin's version, Modo's, Windows', the graphics card and its driver, the engines chosen) and the
end of the Render Log and of the MoonRay Terminal. It is shown first, to be read and changed: it becomes a public issue.
Their user name, computer name, home folder and e-mail addresses are taken out of it, and anything that looks like a key.

Sent through the artist's own browser and GitHub account: Report on GitHub opens the repository's new-issue page with
the title and a shortened report filled in, for them to submit. A key to post issues cannot ship in the kit (anyone could
take it out). The page's address holds only so much, so the full report is put on the clipboard and saved as a file
beside the kit's cache, for pasting into the issue or dropping onto it. No labels or template are named in the address:
GitHub answers 404 to a visitor without the permission a label needs."""
import datetime
import os
import platform
import re
import subprocess
import urllib.parse
from pathlib import Path

REPOSITORY = 'Pbaroque20/MoonRayForModo'
NEW_ISSUE = 'https://github.com/%s/issues/new' % REPOSITORY
# The longest address the new-issue page is opened with: GitHub answers "414 URI Too Long" past its limit (about 8 KB).
URL_MOST = 7000
# The most lines of each log the full report holds.
LOG_LINES = 400
TITLE_MOST = 120
TITLE_PREFIX = '[Engine report] '
# Email Report's address: the plugin's author's (the user, 2026-12-22: the one his site's contact form sends to).
REPORT_EMAIL = 'contact@tobarmediadesign.com'
# What most e-mail takes as an attachment (25 MB, less its encoding): a scene package larger is shared by a link.
EMAIL_MOST = 20 << 20
# The longest mailto: address opened (mail programs cut or refuse longer ones): the report itself goes as a file.
MAILTO_MOST = 1800


def redact(text, home=None, user=None, computer=None):
    """text with what names the artist or their machine taken out: their home folder (%USERPROFILE%), user name
    (<user>), computer name (<computer>), e-mail addresses (<email>) and anything that looks like a key (<hidden>)."""
    text = str(text or '')
    home = os.path.expanduser('~') if home is None else home
    user = (os.environ.get('USERNAME') or '') if user is None else user
    computer = (os.environ.get('COMPUTERNAME') or '') if computer is None else computer
    if home and len(home) > 3:
        # As logs write it: with either slash, doubled backslashes (JSON), and Windows' short 8.3 form of its last part.
        forms = {home, home.replace('\\', '/'), home.replace('\\', '\\\\'), home.replace('/', '\\')}
        parent, _, last = home.replace('/', '\\').rpartition('\\')
        if parent and len(last) > 8:
            short = parent + '\\' + re.sub(r'[^A-Za-z0-9]', '', last)[:6].upper() + '~1'
            forms |= {short, short.replace('\\', '/'), short.replace('\\', '\\\\')}
        for form in sorted(forms, key=len, reverse=True):
            text = re.sub(re.escape(form), '%USERPROFILE%', text, flags=re.IGNORECASE)
    for name, mark in ((user, '<user>'), (computer, '<computer>')):
        if name and len(name) >= 3:
            text = re.sub(r'(?<![A-Za-z0-9])' + re.escape(name) + r'(?![A-Za-z0-9])', mark, text, flags=re.IGNORECASE)
    text = re.sub(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}', '<email>', text)
    # GitHub's keys, and a key, token or password written as name=value or name: value.
    text = re.sub(r'\b(gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b', '<hidden>', text)
    text = re.sub(r'(?i)\b(token|password|passwd|secret|api[_-]?key|authorization)(\s*[=:]\s*)("[^"]*"|\S+)', r'\1\2<hidden>', text)
    return text


# A line of MoonRay's tile rectangles (x0,y0,x1,y1 ...), as XPU prints them by the thousand: no use in a report. A tester's
# report (2026-12-21, CUDA error 719) was its Render Log of them and its Terminal of one block of OptiX statistics 28
# times over, and nothing of what XPU2 said before it left the scene.
_TILE = re.compile(r'\d+,\d+(?:,\d+,\d+)?')
# Lines looked at for repeats and tile lists: the report shows the last of them only.
_LOOKED = 4000
_STAMP = re.compile(r'^\d\d:\d\d:\d\d ')


def tile_list(line):
    """Whether a line is mostly MoonRay's tile rectangles."""
    words = line.split()
    return len(words) >= 6 and sum(1 for word in words if _TILE.fullmatch(word)) >= 0.8 * len(words)


def collapse(lines):
    """Lines with each block repeated in a row kept once, and how many times it came said; their times aside."""
    keys = [_STAMP.sub('', line) for line in lines]
    out, i, n = [], 0, len(lines)
    while i < n:
        best = None
        for size in range(1, 41):
            if i + 2 * size > n:
                break
            block = keys[i:i + size]
            times = 1
            while i + (times + 1) * size <= n and keys[i + times * size:i + (times + 1) * size] == block:
                times += 1
            if (times >= 3 or (times >= 2 and size >= 3)) and (best is None or size * times > best[0] * best[1]):
                best = (size, times)
        if best:
            size, times = best
            out.extend(lines[i:i + size])
            out.append('(the %s above, %d times in all)' % ('line' if size == 1 else '%d lines' % size, times))
            i += size * times
        else:
            out.append(lines[i])
            i += 1
    return out


def tidied(lines):
    """Lines as a report shows them: the plugin's packets (@@) and MoonRay's tile lists left out, said once; repeats
    collapsed."""
    lines = [line for line in lines[-_LOOKED:] if not line.startswith('@@')]
    # Blank lines in a row are one.
    lines = [line for k, line in enumerate(lines) if line.strip() or not (k and not lines[k - 1].strip())]
    tiles = sum(1 for line in lines if tile_list(line))
    kept = collapse([line for line in lines if not tile_list(line)])
    return (['(%d line%s of MoonRay\'s tile lists left out)' % (tiles, '' if tiles == 1 else 's')] if tiles else []) + kept


def terminal_text(entries, most=LOG_LINES, source=None):
    """The MoonRay Terminal's last lines (terminal.entries: serial, time, kind, source, text), the packets MoonRay prints
    for the plugin left out, each with its time and source; source: only that program's (xpu2_text)."""
    from .terminal import PACKET_PREFIX
    lines = []
    for _serial, when, kind, said_by, text in entries:
        text = str(text)
        if text.startswith(PACKET_PREFIX) or ' ' + PACKET_PREFIX in text[:40]:
            continue
        if source is not None and said_by != source:
            continue
        stamp = datetime.datetime.fromtimestamp(when).strftime('%H:%M:%S') if when else ''
        lines.append('%s %-6s %s: %s' % (stamp, kind, said_by, text))
    return '\n'.join(tidied(lines)[-most:])


# What the Terminal calls XPU2's session (persistent.Session.engine_name).
XPU2_SOURCE = 'MoonRay XPU2'


def xpu2_text(entries, most=80):
    """XPU2's own last lines in the Terminal: where XPU2 left the scene to MoonRay, what it said before, which MoonRay's
    lines after it pushed out of the Terminal's last lines."""
    return terminal_text(entries, most, source=XPU2_SOURCE)


def last_lines(text, most=LOG_LINES):
    return '\n'.join(tidied(str(text or '').splitlines())[-most:])


def _nvidia():
    """The first NVIDIA card's name, driver and memory, as nvidia-smi says ('' where it cannot be asked)."""
    try:
        done = subprocess.run(['nvidia-smi', '--query-gpu=name,driver_version,memory.total', '--format=csv,noheader', '-i', '0'],
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=4,
                              creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        if done.returncode == 0 and done.stdout.strip():
            name, driver, memory = (part.strip() for part in done.stdout.decode('utf-8', 'replace').splitlines()[0].split(',')[:3])
            return '%s, driver %s, %s' % (name, driver, memory)
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        pass
    return ''


def _memory():
    """The machine's memory, what is free of it, and what Windows can still commit, RAM and page file together, which is what
    a graphics card's memory needs as well ('' where it cannot be asked)."""
    try:
        import ctypes

        class Status(ctypes.Structure):
            _fields_ = [('length', ctypes.c_ulong), ('load', ctypes.c_ulong), ('total', ctypes.c_ulonglong), ('free', ctypes.c_ulonglong),
                        ('page_total', ctypes.c_ulonglong), ('page_free', ctypes.c_ulonglong), ('virtual_total', ctypes.c_ulonglong),
                        ('virtual_free', ctypes.c_ulonglong), ('extended', ctypes.c_ulonglong)]
        status = Status()
        status.length = ctypes.sizeof(Status)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return '%.0f GB, %.1f GB of it free (Windows can commit %.1f GB more, RAM and page file together)' % (
                status.total / 1024 ** 3, status.free / 1024 ** 3, status.page_free / 1024 ** 3)
    except Exception:
        pass
    return ''


def modo_version(number):
    """Modo's version as it says it (16.1v9) from the number its platform service gives (1619)."""
    try:
        number = int(number)
    except (TypeError, ValueError):
        return str(number)
    return '%d.%dv%d' % (number // 100, number // 10 % 10, number % 10) if number >= 1000 else str(number)


def setup():
    """The plugin's, Modo's and the machine's versions, as (label, value) pairs."""
    from . import __version__, build_number, MOONRAY_RELEASE
    rows = [('MoonRay for Modo', '%s (build %s), OpenMoonRay %s' % (__version__, build_number(), MOONRAY_RELEASE))]
    try:
        import lx
        found = lx.service.Platform()
        rows.append(('Modo', '%s (build %s)' % (modo_version(found.AppVersion()), found.AppBuild())))
    except Exception:
        pass
    rows.append(('Windows', platform.version() or platform.platform()))
    try:
        from . import hardware
        rows.append(('Processor', hardware.cpu()))
    except Exception:
        pass
    rows.append(('Graphics card', _nvidia() or 'no NVIDIA card found'))
    # Why a program failed on the card, in the driver's own words (CUDA says only "error 719"), and GPU scheduling.
    try:
        from . import gpu_events
        rows += gpu_events.rows()
    except Exception:
        pass
    rows.append(('Memory', _memory()))
    return [(label, value) for label, value in rows if value]


def engines(panel):
    """The engines the preview and renders use now, as (label, value) pairs ([] where the panel cannot say)."""
    rows = []
    try:
        from . import native
        engine = panel._engine()
        if engine == 'moonlightipr':
            preview = 'MoonLightIPR'
        else:
            preview = 'XPU2' if native.xpu2() else 'MoonRay (%s)' % (panel._settings_values().get('execution_mode', 'auto'))
            if native.xpu2() and panel.rt.isChecked():
                preview += ', RT by %s' % ('Rhea' if native.xpu2_rt_engine() == 'rhea' else 'XPU2')
        rows.append(('Preview', preview + (', realtime on' if panel.ipr_mode.isChecked() else '')))
        session = getattr(panel.renderer, 'session', None)
        refused = getattr(session, 'xpu2_refused', None) if session is not None else None
        if refused:
            rows.append(('XPU2 left the scene to MoonRay XPU', str(refused)))
        # XPU2 started again with safe GPU stacks after one of its GPU programs failed (persistent.py).
        if native.xpu2_safe_stacks():
            rows.append(('XPU2 GPU stacks', 'safe (larger), after a GPU program failed in this Modo session'))
    except Exception:
        pass
    # A Modo that ended, or was ended, while the kit read a scene's meshes on several threads (unfinished.py).
    try:
        from . import scene_reading, unfinished
        scenes = unfinished.notes(scene_reading.adapter_mark())
        if scenes:
            rows.append(('Meshes', 'read by the render cache alone for %s, whose reading Modo did not finish, the last on %s' % (
                'every scene: there were %d' % len(scenes) if len(scenes) >= unfinished.ENOUGH else 'one scene', max(scenes.values()))))
    except Exception:
        pass
    # Whether Windows would start the runtime's programs: a tester's maketx could not (an older libOpenImageIO left by an
    # update asked for FFmpeg's DLLs, gone from 0.6.4), and the report said nothing of why (dll_check).
    try:
        from . import dll_check, native
        programs = []
        for name in ('moonray.exe', 'maketx.exe', 'oiiotool.exe'):
            try:
                programs.append(native.tool(name))
            except ValueError:
                programs.append(name)
        rows.append(('Runtime', dll_check.runtime_check(programs) or 'complete: every DLL moonray.exe, maketx.exe and oiiotool.exe need is there'))
        # XPU2 renders only where MoonRay can be kept loaded (persistent.NOT_KEPT).
        from . import persistent
        if not persistent.supported(Path(programs[0]).parent):
            rows.append(('MoonRay kept loaded', 'no: moonray.exe is not the one modo-session.json was written for, so XPU2 is not used'))
    except Exception:
        pass
    # Whether an update left files of another version behind.
    try:
        from . import install_audit
        rows.append(('Files', install_audit.report(panel.runtime_path())))
    except Exception:
        pass
    return rows


def reason_of(panel):
    """Why the last render failed, or why XPU2 left the scene to MoonRay XPU; '' where nothing went wrong that the panel
    knows of."""
    for found in (getattr(panel, '_failure', None), getattr(panel, '_last_failure', None), getattr(panel, '_fallback_notice', None)):
        if found:
            return str(found)
    return ''


def title_of(reason, engine=''):
    first = (str(reason or '').strip().splitlines() or [''])[0]
    first = re.sub(r'^Render unavailable:\s*', '', first)
    words = (engine + ': ' if engine else '') + (first or 'a problem')
    return TITLE_PREFIX + (words if len(words) <= TITLE_MOST else words[:TITLE_MOST - 3].rstrip() + '...')


def compose(reason, doing, setup_rows, render_log, terminal, log_lines=LOG_LINES, note='', xpu2='', scene_rows=(), package=''):
    """The report in Markdown, with at most log_lines of each log. note: a line at its end (the shortened report's
    pointer to the full one). xpu2: XPU2's own last lines (xpu2_text), a section of their own where there are any.
    scene_rows: the scene in numbers (scene_summary); package: the scene package made for it (package_words)."""
    def block(text):
        text = last_lines(text, log_lines)
        # A fence the log itself cannot close.
        return '````text\n%s\n````' % (text or '(empty)')
    parts = ['### What happened', str(reason or '').strip() or '(no failure recorded: reported by hand)', '',
             '### What I was doing', str(doing or '').strip() or '(not said)', '',
             '### Setup'] + ['- **%s:** %s' % (label, value) for label, value in setup_rows]
    if scene_rows:
        parts += ['', '### Scene'] + ['- **%s:** %s' % (label, value) for label, value in scene_rows]
    if package:
        parts += ['', '### Scene package', package]
    parts += ['', '### Render Log (its last lines)', block(render_log)]
    if str(xpu2 or '').strip():
        parts += ['', '### XPU2\'s last lines', block(xpu2)]
    parts += ['', '### MoonRay Terminal (its last lines)', block(terminal)]
    if note:
        parts += ['', note]
    parts += ['', '_Made by MoonRay for Modo\'s Report a Problem window._']
    return '\n'.join(parts)


def issue_url(title, body):
    return NEW_ISSUE + '?' + urllib.parse.urlencode({'title': title, 'body': body}, quote_via=urllib.parse.quote)


def _pointer(saved_name):
    return ('_The full report is on the clipboard and saved as `%s`: paste it here or drop the file onto this issue._' % saved_name
            if saved_name else '_The full report is longer: paste it here from the clipboard._')


def fitted(title, text, saved_name=''):
    """The new-issue page's address with text as it is where it fits in URL_MOST, else its beginning, as much as fits,
    and a pointer to the full report; and whether it was cut."""
    url = issue_url(title, text)
    if len(url) <= URL_MOST:
        return url, False
    tail = '\n\n...\n\n' + _pointer(saved_name)
    low, high = 0, len(text)
    while low < high:  # the longest beginning that fits
        middle = (low + high + 1) // 2
        if len(issue_url(title, text[:middle] + tail)) <= URL_MOST:
            low = middle
        else:
            high = middle - 1
    return issue_url(title, text[:low] + tail), True


def issue_link(title, reason, doing, setup_rows, render_log, terminal, saved_name='', xpu2='', scene_rows=(), package=''):
    """The new-issue page's address with the report in it, its logs cut to as many last lines as fit in URL_MOST, and
    whether they were cut."""
    note = _pointer(saved_name)
    for lines in (LOG_LINES, 200, 120, 80, 50, 30, 20, 12, 6, 0):
        cut = lines < LOG_LINES
        url = issue_url(title, compose(reason, doing, setup_rows, render_log, terminal, lines, note if cut else '', xpu2,
                                       scene_rows, package))
        if len(url) <= URL_MOST:
            return url, cut
    # Still too long (a reason or a description pages long): its beginning, as much as fits.
    return fitted(title, compose(reason, doing, setup_rows, '', '', 0), saved_name)[0], True


def reports_folder():
    try:
        from .cache_folder import root
        folder = Path(root()) / 'engine-reports'
    except Exception:
        folder = Path(os.environ.get('TEMP') or '.') / 'MoonRayForModo-engine-reports'
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def save(text, folder=None):
    """The full report written as a Markdown file in the reports folder; its path."""
    folder = Path(folder) if folder else reports_folder()
    path = folder / ('engine-report-%s.md' % datetime.datetime.now().strftime('%Y%m%d-%H%M%S'))
    path.write_text(text, encoding='utf-8')
    return path


def _megabytes(count):
    return '%.1f GB' % (count / float(1 << 30)) if count >= 1 << 30 else '%.1f MB' % (count / float(1 << 20))


def changed_settings(stored):
    """The Render Settings of a scene that are not as the kit ships them, each with the kit's own value behind it, for a report.
    Two of a tester's reports (2026-12-28: clouds and air that were solid, spheres with the flat sides of their cage) came of
    two settings, at 0 and at 1, and nothing in a report said how they stood."""
    from . import render_channels, scene_settings, takes
    return takes.said(render_channels.fixed_complete(), scene_settings.complete(stored)) or 'all as the kit ships them'


def scene_summary():
    """The scene in numbers, as (label, value) pairs for a report's Scene section: what makes it heavy or unusual (its
    meshes and polygons, materials, texture maps and their files on disk, lights, volumes, the picture's size), no
    item's name. A tester's two scenes left XPU2 for MoonRay XPU with CUDA error 719, and their reports said nothing of
    what the scenes held (2026-12-21). [] where Modo cannot be read."""
    rows = []
    try:
        import modo
        scene = modo.Scene()
    except Exception:
        return rows
    from collections import Counter

    def tried(label, make):
        try:
            value = make()
            if value:
                rows.append((label, value))
        except Exception:
            pass
    tried('Scene file', lambda: Path(scene.filename).name if getattr(scene, 'filename', None) else '(not saved)')
    items = list(scene.items())
    kinds = Counter(item.type for item in items)

    def meshes():
        polygons = vertices = 0
        for mesh in scene.items('mesh', superType=False):
            try:
                geometry = mesh.geometry
                polygons += int(geometry.numPolygons)
                vertices += int(geometry.numVertices)
            except Exception:
                pass
        return '%d (%s polygons, %s vertices), %d mesh instances, %d replicators' % (
            kinds.get('mesh', 0), format(polygons, ','), format(vertices, ','), kinds.get('meshInst', 0), kinds.get('replicator', 0))
    tried('Meshes', meshes)

    def settings():
        from . import properties
        return changed_settings(properties.scene_settings())
    tried('Render Settings changed', settings)
    tried('Materials', lambda: '%d Modo materials, %d others (MoonRay, MaterialX)' % (
        kinds.get('advancedMaterial', 0), sum(n for kind, n in kinds.items() if kind.startswith('material.'))))

    def textures():
        sizes, missing = [], 0
        for clip in scene.items('videoStill'):
            try:
                name = clip.channel('filename').get()
            except Exception:
                name = None
            if name and os.path.isfile(name):
                sizes.append(os.path.getsize(name))
            else:
                missing += 1
        return '%d image maps; %d image files, %s on disk%s%s' % (
            kinds.get('imageMap', 0), len(sizes) + missing, _megabytes(sum(sizes)),
            ', the largest %s' % _megabytes(max(sizes)) if sizes else '', ', %d not found' % missing if missing else '')
    tried('Textures', textures)
    lights = Counter(item.type for item in scene.items('light', superType=True))
    tried('Lights', lambda: ', '.join('%s %d' % (kind, n) for kind, n in lights.most_common()) or 'none')
    volumes = {kind: n for kind, n in kinds.items() if re.search(r'volume|vdb|fog|cloud|rain|sprite|blob|fur', kind, re.I)}
    tried('Volumes, fur and particles', lambda: ', '.join('%s %d' % (kind, n) for kind, n in sorted(volumes.items())))

    def picture():
        # As it is rendered: the camera's own where it has a resolution of its own or a film gate that is locked.
        render = scene.renderItem
        plain = int(render.channel('resX').get()), int(render.channel('resY').get())
        try:
            from . import host
            size = tuple(host.picture_size(scene, host.rendered_camera(scene)))
        except Exception:
            size = plain
        return '%d x %d%s, frames %d to %d' % (size + ('' if size == plain else " (the camera's; %d x %d in the Render item)" % plain,
                                                       int(round(float(render.channel('first').get()))), int(round(float(render.channel('last').get())))))
    tried('Picture', picture)
    tried('Items by kind', lambda: ', '.join('%s %d' % (kind, n) for kind, n in kinds.most_common(14)))
    return rows


def package_words(info):
    """The scene package as the report says it: its file, its size, and its textures packed or left out."""
    if not info:
        return ''
    said = '`%s`, %s' % (info['name'], _megabytes(info['bytes']))
    if info.get('textures'):
        said += (', with its %d texture files' % info['textures'] if info['with_textures'] else
                 ', its %d texture files (%s) left out' % (info['textures'], _megabytes(info['texture_bytes'])))
    if info.get('missing'):
        said += ', %d files the scene names not found on this machine' % info['missing']
    return said + ('.' if info['bytes'] <= EMAIL_MOST else
                   '. Too large for most e-mail: share it through a file-sharing service and put its link in the message.')


def package_scene(panel, textures=True, progress=None):
    """The scene as MoonRay and XPU2 render it, packed into a ZIP in the reports folder for the artist to send with a
    report (Package for Render's own packing, render_package, its runtime left out): its scenes (RDLA and RDLB) and,
    with textures, every file they name; without, the textures named by empty paths. No path of the artist's machine is
    left in the scenes (render_package.pack's blank_missing), and their names are taken out of the package's README and
    manifest (redact). progress(what): told as it goes. Returns (the ZIP's path, info for package_words)."""
    import shutil
    import tempfile
    import zipfile
    from . import native, render_package, __version__
    from .preferences import Preferences
    runtime = native.find_runtime(Preferences().get('runtime') or native.default_runtime())
    told = progress or (lambda what: None)
    told('Writing the scene')
    staged = panel._render_package_stage(None, 'split', lambda done, total: True)
    work = Path(tempfile.mkdtemp(prefix='moonray-report-scene-'))
    try:
        checked = render_package.check(staged)
        found = [entry for entry in checked['found'] if entry['kind'] == 'Textures']
        folder = work / 'scene'
        render_package.pack(staged, checked, folder, runtime, False, 'auto', render_package.switches_now(runtime), __version__,
                            lambda done, total, what: told(what), leave_out=() if textures else ('Textures',), blank_missing=True)
        for name in ('README.txt', 'manifest.json'):
            held = folder / name
            if held.is_file():
                held.write_bytes(redact(held.read_bytes().decode('utf-8')).encode('utf-8'))
        stamp = datetime.datetime.now().strftime('%Y%m%d-%H%M%S')
        target = reports_folder() / ('moonray-scene-%s.zip' % stamp)
        files = sorted(f for f in folder.rglob('*') if f.is_file())
        with zipfile.ZipFile(str(target), 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            for number, held in enumerate(files):
                told('Zipping %d of %d files' % (number + 1, len(files)))
                archive.write(str(held), (Path('moonray-scene') / held.relative_to(folder)).as_posix())
    finally:
        staged.discard()
        shutil.rmtree(str(work), ignore_errors=True)
    return target, {'name': target.name, 'bytes': target.stat().st_size, 'textures': len(found),
                    'texture_bytes': sum(entry['bytes'] for entry in found), 'with_textures': bool(textures),
                    'missing': len(checked['missing'])}


def email_body(reason, setup_rows, report_name, package=None):
    """A report e-mail's text: what happened, the setup, and the files to attach (the report saved, the scene package);
    the report itself goes as its file, the address holding only so much (MAILTO_MOST)."""
    first = (str(reason or '').strip().splitlines() or ['(no failure recorded: reported by hand)'])[0]
    lines = ['What happened: ' + first, '', 'Setup:'] + ['- %s: %s' % (label, value) for label, value in setup_rows] + [
        '', 'Attached: the full report, %s (it is on the clipboard too, to paste here).' % report_name]
    if package:
        lines.append('Attached: the scene, %s.' % package['name'] if package['bytes'] <= EMAIL_MOST else
                     'The scene, %s (%s), is too large to attach: its link: ' % (package['name'], _megabytes(package['bytes'])))
    lines += ['', 'What I was doing: ']
    body = '\n'.join(lines)
    return body if len(body) <= 1200 else body[:1197] + '...'


def mailto(subject, body, address=REPORT_EMAIL):
    """The mailto: address opening the artist's e-mail program addressed, its subject and text filled in, as long as
    fits MAILTO_MOST (the text cut short where it is longer)."""
    def made(text):
        return 'mailto:%s?%s' % (urllib.parse.quote(address, safe='@'),
                                 urllib.parse.urlencode({'subject': subject, 'body': text}, quote_via=urllib.parse.quote))
    url = made(body)
    while len(url) > MAILTO_MOST and body:
        body = body[:max(0, len(body) - 100)]
        url = made(body + '...')
    return url


def gather(panel):
    """What the report is made from now: (reason, setup rows, Render Log, Terminal), each with the artist's names taken out."""
    from . import terminal
    renderer = getattr(panel, 'renderer', None)
    render_log = (getattr(renderer, 'log', '') or '') + (getattr(renderer, 'backend_log', '') or '')
    rows = setup() + engines(panel)
    return (redact(reason_of(panel)), [(label, redact(value)) for label, value in rows], redact(render_log),
            redact(terminal_text(terminal.entries())))


def preview_panel():
    """The preview window where it is open (its last failure and Render Log go in the report), else None."""
    import sys
    module = sys.modules.get(__package__ + '.panel')
    if module is None:
        return None
    # The panel's own list (live_panels), never a look through all of Modo's widgets, which crashed Modo as it quit.
    return next(iter(module.live_panels()), None)


def show_from_menu():
    """MoonRay > Report a Problem...: the window, made from the preview window where it is open, else from the Terminal
    and the setup alone."""
    show(preview_panel())


def show(panel):
    """The Report a Problem window: the report to read and change, then sent through the browser to GitHub."""
    from PySide2 import QtCore, QtGui, QtWidgets
    reason, rows, render_log, terminal_log = gather(panel)
    from . import terminal as _terminal
    xpu2_log = redact(xpu2_text(_terminal.entries()))
    scene_rows = [(label, redact(value)) for label, value in scene_summary()]
    engine = next((value.split(',')[0] for label, value in rows if label == 'Preview'), '')
    dialog = QtWidgets.QDialog(panel)
    dialog.setWindowTitle('Report a Problem')
    dialog.resize(820, 640)
    layout = QtWidgets.QVBoxLayout(dialog)
    form = QtWidgets.QFormLayout()
    title = QtWidgets.QLineEdit(title_of(reason, engine))
    form.addRow('Title', title)
    doing = QtWidgets.QPlainTextEdit()
    doing.setPlaceholderText('What were you doing when it went wrong? (opening a scene, dragging the camera, rendering an '
                             'animation...) Steps to make it happen again help most.')
    doing.setFixedHeight(70)
    form.addRow('What you were doing', doing)
    layout.addLayout(form)
    privacy = QtWidgets.QLabel('Report on GitHub opens a new issue on %s in your browser with this report in it, which becomes '
                               'public once you submit it. Email Report opens your e-mail program addressed to %s instead, for '
                               'the plugin\'s author alone. Your user name, computer name and home folder are taken out: read the '
                               'rest, scene and folder names among it, and change anything you would rather not share first. '
                               'Package the Scene puts your whole scene in a file beside the report, to send with it if you '
                               'choose: nothing leaves your computer by itself.' % (REPOSITORY, REPORT_EMAIL))
    privacy.setWordWrap(True)
    privacy.setStyleSheet('QLabel{background-color:#f2e3a3;color:#2b2610;border-radius:3px;padding:6px;}')
    layout.addWidget(privacy)
    text = QtWidgets.QPlainTextEdit()
    text.setFont(QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.FixedFont))
    layout.addWidget(text, 1)
    held = {'edited': False, 'saved': None, 'package': None}

    def refill():
        if held['edited']:
            return
        text.blockSignals(True)
        text.setPlainText(compose(reason, doing.toPlainText(), rows, render_log, terminal_log, xpu2=xpu2_log, scene_rows=scene_rows,
                                  package=package_words(held['package'])))
        text.blockSignals(False)
    refill()
    doing.textChanged.connect(refill)
    text.textChanged.connect(lambda: held.update(edited=True))
    said = QtWidgets.QLabel('')
    said.setWordWrap(True)
    layout.addWidget(said)
    buttons = QtWidgets.QHBoxLayout()
    layout.addLayout(buttons)

    def full():
        # What the window shows (changed or not), with anything newly typed in it taken out again.
        return redact(text.toPlainText())

    def saved():
        held['saved'] = save(full())
        return held['saved']

    def send():
        report = full()
        path = saved()
        QtWidgets.QApplication.clipboard().setText(report)
        # What they typed has their names taken out too.
        named = redact(title.text()) or title_of(reason, engine)
        if held['edited']:
            # Changed by hand: sent as it is, its beginning where it does not fit.
            url, cut = fitted(named, report, path.name)
        else:
            url, cut = issue_link(named, reason, redact(doing.toPlainText()), rows, render_log, terminal_log, path.name, xpu2_log,
                                  scene_rows, package_words(held['package']))
        QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromEncoded(url.encode('ascii')))
        said.setText(('GitHub is open in your browser with the report filled in: sign in if asked, then press Submit new issue. '
                      + ('Its logs were shortened to fit: the full report is on the clipboard and saved as %s, to paste into the '
                         'issue or drop onto it.' % path if cut else 'It is also saved as %s.' % path)))

    def copy():
        QtWidgets.QApplication.clipboard().setText(full())
        said.setText('The report is on the clipboard.')

    def keep():
        path = saved()
        said.setText('Saved as %s.' % path)
        QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(path.parent)))

    def email():
        report = full()
        path = saved()
        QtWidgets.QApplication.clipboard().setText(report)
        named = redact(title.text()) or title_of(reason, engine)
        url = mailto(named, email_body(reason, rows, path.name, held['package']))
        QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromEncoded(url.encode('ascii')))
        # The files to attach, shown in their folder (the report selected) to drag into the message.
        try:
            subprocess.Popen(['explorer', '/select,', str(path)])
        except OSError:
            QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(path.parent)))
        package = held['package']
        said.setText('Your e-mail program is open, addressed to %s. Attach %s from the folder now open%s; the full report is '
                     'on the clipboard too.' % (REPORT_EMAIL, path.name, (
                         (' and the scene, %s' % package['name']) if package and package['bytes'] <= EMAIL_MOST else
                         (' (the scene, %s, is too large for e-mail: share it by a link)' % package['name']) if package else '')))

    def package():
        if panel is None or not hasattr(panel, '_render_package_stage'):
            said.setText('Open the preview window (MoonRay > Preview) and Report a Problem from it to package the scene.')
            return
        busy = QtWidgets.QProgressDialog('Packaging the scene...', None, 0, 0, dialog)
        busy.setWindowTitle('Package the Scene')
        busy.setWindowModality(QtCore.Qt.WindowModal)
        busy.setMinimumDuration(0)
        busy.show()

        def progress(what):
            busy.setLabelText(what if len(what) < 90 else what[:40] + '...' + what[-45:])
            QtWidgets.QApplication.processEvents()
        try:
            target, info = package_scene(panel, textures.isChecked(), progress)
        except Exception as exc:
            busy.close()
            said.setText('The scene could not be packaged: %s' % redact(str(exc)))
            return
        busy.close()
        held['package'] = info
        refill()
        said.setText('The scene is packaged: %s (%s). %s' % (target, _megabytes(info['bytes']), (
            'Email Report attaches it with the report.' if info['bytes'] <= EMAIL_MOST else
            'It is too large for most e-mail: share it through a file-sharing service and send its link, or package it '
            'again without textures.')))
        try:
            subprocess.Popen(['explorer', '/select,', str(target)])
        except OSError:
            pass
    scene_row = QtWidgets.QHBoxLayout()
    layout.insertLayout(layout.indexOf(said), scene_row)
    packing = QtWidgets.QPushButton('Package the Scene...')
    packing.setToolTip('Put the scene, as MoonRay and XPU2 render it, in a ZIP beside the report, to send with it: what lets '
                       'the problem be seen again on another machine')
    packing.clicked.connect(package)
    scene_row.addWidget(packing)
    textures = QtWidgets.QCheckBox('With its textures')
    textures.setChecked(True)
    textures.setToolTip('Off: the textures left out, for a package small enough for e-mail (they matter where the '
                        'problem is in them)')
    scene_row.addWidget(textures)
    scene_row.addStretch()
    for label, action, tip in (('Report on GitHub...', send, 'Open the new-issue page of %s in your browser, filled in with this report' % REPOSITORY),
                               ('Email Report...', email, 'Open your e-mail program with a message to %s, and the report saved to '
                                                          'attach' % REPORT_EMAIL),
                               ('Copy Report', copy, 'Put the report on the clipboard'),
                               ('Save Report', keep, 'Save the report as a file and show its folder')):
        button = QtWidgets.QPushButton(label)
        button.setToolTip(tip)
        button.clicked.connect(action)
        buttons.addWidget(button)
    buttons.addStretch()
    close = QtWidgets.QPushButton('Close')
    close.clicked.connect(dialog.accept)
    buttons.addWidget(close)
    dialog.exec_()
