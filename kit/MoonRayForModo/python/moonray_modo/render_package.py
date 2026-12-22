# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Package for Render (MoonRay > Package for Render...): the scene as MoonRay renders it, packed into one folder to hand
to someone else to render there. The user, 2026-12-18: "do we have some kind of 'consolidate' or 'flightcheck' option
that writes out a RDLA/B file together with all textures being used and the path names being relative not absolute to
be passed over to someone to be rendered there?"

The scenes are written into a staging folder first (Staged.add), as MoonRay is given them. Every string they hold is read
for absolute paths, whole (a texture, a fur file, a volume, a light profile) or among the fields of a description (the
render booleans' grids), and each is found on disk or not (check): that is the flight check, shown before anything is
packed. Packing (pack) copies every file found into assets/, rewrites each scene's strings to name it there by a path
relative to the package, writes each scene in the format chosen (RDLA, RDLB, or both), and writes render.bat (which
renders from the package's folder, as relative paths need, with the MoonRay runtime and every MoonRay Source Override
as Modo starts MoonRay), manifest.json (each file's source, size and SHA-256) and README.txt. The runtime itself, the
MoonRay for Modo one without the MoonLightIPR preview, can be packed too."""
import hashlib
import json
import os
import re
import shutil
import tempfile
import time
from pathlib import Path

from .cpu_isa import portable_root

# A string of RDLA (Lua): its text between quotes, escapes included.
STRING = re.compile(r'"((?:[^"\\]|\\.)*)"', re.S)
# What a string holding a path has in it (written forward or back): passed over quickly where it has neither.
_PATHLIKE = re.compile(r'[A-Za-z]:(?:/|\\\\)|^(?://|\\\\\\\\)')
# An absolute path: a drive's, or a share's.
_ABSOLUTE = re.compile(r'^(?:[A-Za-z]:[\\/]|\\\\|//)')
_SIMPLE = {'n': '\n', 't': '\t', 'r': '\r', 'a': '\a', 'b': '\b', 'f': '\f', 'v': '\v', '\\': '\\', '"': '"', "'": "'",
           '\n': '\n'}
_ESCAPE = re.compile(r'\\(\d{1,3}|.)', re.S)

# What each file found is listed as, by its type; any other file is listed as Other.
KINDS = (('Textures', {'.tx', '.exr', '.hdr', '.png', '.jpg', '.jpeg', '.tif', '.tiff', '.tga', '.bmp', '.pfm', '.psd',
                       '.gif', '.dds', '.iff', '.ptex', '.ppm', '.sgi', '.rgb', '.webp'}),
         ('Fur', {'.mfc'}),
         ('Render boolean grids', {'.msdf'}),
         ('Volumes', {'.vdb', '.nvdb'}),
         ('Light profiles', {'.ies'}),
         ('Colour', {'.cube', '.ocio', '.spi1d', '.spi3d', '.csp', '.3dl', '.lut', '.clf', '.ctf'}),
         ('Geometry', {'.abc', '.usd', '.usda', '.usdc', '.usdz', '.obj', '.rdla', '.rdlb', '.ply'}))
# The notice the kit gives a texture not on this machine (rdla.scene_text): the scene names it by an empty path then.
MISSING_TEXTURE = 'Texture not found, rendered without it: '
# Never packed: a Modo scene a scene's notes name, and programs.
SKIPPED = {'.lxo', '.lxl', '.lxp', '.exe', '.dll', '.so', '.proxy', '.py', '.pyc'}
# The runtime's parts left out of a packed runtime: MoonLightIPR's preview, which MoonRay does not use.
RUNTIME_LEFT_OUT = ('moonlightipr', '__pycache__')


def unescape(raw):
    """A Lua string's text from what is between its quotes: \\\\, \\", \\n, \\t... and \\ddd (a byte, written in
    decimal), as the kit writes them (rdla._string) and MoonRay reads them."""
    if '\\' not in raw:
        return raw
    out, at = bytearray(), 0
    for found in _ESCAPE.finditer(raw):
        out += raw[at:found.start()].encode('utf-8', 'surrogateescape')
        code = found.group(1)
        if code.isdigit():
            out.append(int(code) & 255)
        else:
            out += _SIMPLE.get(code, code).encode('utf-8', 'surrogateescape')
        at = found.end()
    out += raw[at:].encode('utf-8', 'surrogateescape')
    return out.decode('utf-8', 'surrogateescape')


def kind_of(path):
    suffix = Path(str(path).replace('<UDIM>', '1001')).suffix.lower()
    for name, suffixes in KINDS:
        if suffix in suffixes:
            return name
    return 'Other'


def _fields(value):
    """A string's value as its fields and what separates them (tabs and newlines: a description's), separators kept."""
    return re.split(r'([\t\n])', value) if ('\t' in value or '\n' in value) else [value]


def files_of(token):
    """The files a path names: its tiles where it is a <UDIM> set, else itself; none where they are not on this machine."""
    if '<UDIM>' in token:
        pattern = Path(token)
        folder = pattern.parent
        if not folder.is_dir():
            return []
        mask = re.compile('^' + re.escape(pattern.name).replace(re.escape('<UDIM>'), r'(\d{4})') + '$', re.I)
        return sorted(p for p in folder.iterdir() if p.is_file() and mask.match(p.name))
    path = Path(token)
    return [path] if path.is_file() else []


def _attribute(text, at):
    """The attribute a string at a place in the scene text is given to (["file"] = ...), where one is named on its line."""
    start = text.rfind('\n', 0, at) + 1
    found = re.search(r'\["([^"]+)"\]\s*=', text[start:at])
    return found.group(1) if found else ''


def references(text):
    """Every absolute path a scene's text names: {path: attribute}, the attribute the first string naming it is given."""
    found = {}
    for match in STRING.finditer(text):
        raw = match.group(1)
        if not _PATHLIKE.search(raw):
            continue
        value = unescape(raw)
        for part in _fields(value):
            if part in ('\t', '\n') or not _ABSOLUTE.match(part):
                continue
            suffix = Path(part.replace('<UDIM>', '1001')).suffix.lower()
            # A file of a type never packed, or a folder (no type of its own): not a file the scene reads.
            if suffix in SKIPPED or not suffix or Path(part).is_dir():
                continue
            found.setdefault(part, _attribute(text, match.start()))
    return found


def relocate(text, mapping):
    """The scene text with each path of mapping (path: its place in the package) written as that place: whole strings
    and a description's fields alike, each string written again as the kit writes strings."""
    from .rdla import string
    if not mapping:
        return text

    def replace(match):
        raw = match.group(1)
        if not _PATHLIKE.search(raw):
            return match.group(0)
        value = unescape(raw)
        parts = _fields(value)
        changed = False
        for index, part in enumerate(parts):
            if part in mapping:
                parts[index] = mapping[part]
                changed = True
        return string(''.join(parts)) if changed else match.group(0)
    return STRING.sub(replace, text)


def file_hash(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as stream:
        for block in iter(lambda: stream.read(1 << 20), b''):
            digest.update(block)
    return digest.hexdigest()


def folder_size(folder, left_out=()):
    total = 0
    for root, folders, files in os.walk(folder):
        folders[:] = [f for f in folders if f not in left_out]
        total += sum(os.path.getsize(os.path.join(root, f)) for f in files)
    return total


class Staged:
    """The scenes of a package as written, before packing: each frame's scene text (and its geometry's binary lists,
    for the binary formats) in a staging folder of its own, made for it and removed by discard()."""
    def __init__(self, kind='rdla'):
        if kind not in ('rdla', 'rdlb', 'split'):
            raise ValueError('Unknown format: %s' % kind)
        self.kind = kind
        self.folder = Path(tempfile.mkdtemp(prefix='moonray-package-'))
        self.frames = []
        self.notices = []
        # Textures the kit could not find as it wrote the scenes (their notices): written as empty paths, not in the text.
        self.missing = []

    def add(self, name, text, payload=None, frame=None, rotation_keys='0', notices=()):
        """One scene, named (scene, frame.0001...): its text, its binary lists where it has them, the frame it is (None:
        the current one), the MOONRAY_MODO_ROTATION_KEYS its camera asks of MoonRay XPU, and the scene's notices."""
        held = self.folder / (name + '.rdla')
        held.write_text(text, encoding='utf-8')
        binary = None
        if payload:
            binary = self.folder / (name + '.payload.rdlb')
            binary.write_bytes(payload)
        self.frames.append({'name': name, 'frame': frame, 'text': held, 'payload': binary, 'rotation_keys': str(rotation_keys)})
        for notice in notices or ():
            if notice not in self.notices:
                self.notices.append(notice)
            if notice.startswith(MISSING_TEXTURE) and notice[len(MISSING_TEXTURE):] not in self.missing:
                self.missing.append(notice[len(MISSING_TEXTURE):])

    def discard(self):
        shutil.rmtree(str(self.folder), ignore_errors=True)


def check(staged):
    """The flight check: every path the staged scenes name, found on this machine or not. Returns
    {'found': [{'path', 'kind', 'files', 'bytes', 'attribute'}], 'missing': [{'path', 'kind', 'attribute'}], 'bytes'}."""
    named = {}
    for frame in staged.frames:
        for path, attribute in references(frame['text'].read_text(encoding='utf-8')).items():
            named.setdefault(path, attribute)
    found, missing, total = [], [], 0
    for path in sorted(named):
        files = files_of(path)
        entry = {'path': path, 'kind': kind_of(path), 'attribute': named[path]}
        if files:
            size = sum(f.stat().st_size for f in files)
            total += size
            found.append(dict(entry, files=[str(f) for f in files], bytes=size))
        else:
            missing.append(entry)
    # And the textures the kit wrote as empty paths, not being on this machine.
    for path in getattr(staged, 'missing', []):
        if path not in named:
            missing.append({'path': path, 'kind': kind_of(path), 'attribute': 'texture'})
    return {'found': found, 'missing': missing, 'bytes': total}


def report(staged, checked, runtime=None, include_runtime=False, notes=()):
    """The flight check as text, for the window."""
    lines = []
    frames = [f['frame'] for f in staged.frames]
    lines.append('Scenes: %d (%s), format %s' % (len(frames), 'the current frame' if frames == [None] else
                 'frames %s to %s' % (frames[0], frames[-1]), {'rdla': 'RDLA', 'rdlb': 'RDLB', 'split': 'RDLA + RDLB'}[staged.kind]))
    by_kind = {}
    for entry in checked['found']:
        held = by_kind.setdefault(entry['kind'], [0, 0])
        held[0] += len(entry['files'])
        held[1] += entry['bytes']
    lines.append('')
    lines.append('Files found: %d, %s' % (sum(v[0] for v in by_kind.values()), megabytes(checked['bytes'])))
    for name in [k for k, _ in KINDS] + ['Other']:
        if name in by_kind:
            lines.append('  %-22s %4d file%s, %s' % (name, by_kind[name][0], '' if by_kind[name][0] == 1 else 's', megabytes(by_kind[name][1])))
    lines.append('')
    if checked['missing']:
        lines.append('MISSING: %d (the package renders without them)' % len(checked['missing']))
        for entry in checked['missing']:
            lines.append('  %s%s' % (entry['path'], ' (%s)' % entry['attribute'] if entry['attribute'] else ''))
    else:
        lines.append('Missing: none')
    lines.append('')
    if runtime is not None:
        if include_runtime:
            lines.append('MoonRay runtime: packed, %s (%s), without the MoonLightIPR preview' % (megabytes(folder_size(portable_root(runtime), RUNTIME_LEFT_OUT)), portable_root(runtime)))
        else:
            lines.append('MoonRay runtime: not packed. render.bat asks for one: the MoonRay for Modo runtime of this kit version, '
                         'as a stock MoonRay lacks the kit\'s own classes and Source Overrides.')
    for note in notes:
        lines.append(note)
    if staged.notices:
        lines.append('')
        lines.append('Scene notices:')
        lines.extend('  ' + notice for notice in staged.notices)
    return '\n'.join(lines)


def megabytes(count):
    return '%.1f MB' % (count / 1048576.0) if count < 1 << 30 else '%.2f GB' % (count / float(1 << 30))


def _placed(path, kind):
    """Where a path's files go in the package: assets/<kind>/<a mark of their folder>/, named as they are."""
    slug = re.sub(r'[^a-z0-9]+', '-', kind.lower()).strip('-')
    mark = hashlib.sha1(str(Path(path).parent).replace('\\', '/').lower().encode('utf-8')).hexdigest()[:10]
    return 'assets/%s/%s' % (slug, mark)


def pack(staged, checked, destination, runtime, include_runtime=False, mode='auto', switches=None, version='',
         progress=None, leave_out=(), blank_missing=False):
    """The package written at destination (a new folder): the files found copied into assets/, the scenes pointing
    there, render.bat, manifest.json and README.txt, and the runtime where asked. switches: the MoonRay Source Overrides
    and XPU scheduling that render.bat starts MoonRay with. progress(done, total, what): told as it goes. Returns
    the folder.

    leave_out: kinds of file (KINDS' names, 'Textures') not copied, each named by an empty path in the scenes, as the kit
    names a texture it cannot find; blank_missing: the files not found named so too. Report a Problem's scene package
    (engine_report) leaves no path of the artist's machine in the scenes with both."""
    from . import scene_export
    destination = Path(destination).expanduser().resolve()
    if destination.exists() and any(destination.iterdir()):
        raise ValueError('Choose a new or empty folder for the package: %s' % destination)
    if mode not in ('auto', 'xpu', 'vectorized', 'scalar'):
        raise ValueError('Unknown render mode: %s' % mode)
    destination.mkdir(parents=True, exist_ok=True)
    left = [entry for entry in checked['found'] if entry['kind'] in leave_out]
    checked = dict(checked, found=[entry for entry in checked['found'] if entry['kind'] not in leave_out])
    steps = len(checked['found']) + len(staged.frames) + (1 if include_runtime else 0)
    done = 0

    def told(what):
        if progress is not None:
            progress(done, steps, what)
    mapping, assets = {}, []
    for entry in checked['found']:
        told('Copying ' + entry['path'])
        place = _placed(entry['path'], entry['kind'])
        folder = destination / place
        folder.mkdir(parents=True, exist_ok=True)
        for source in entry['files']:
            target = folder / Path(source).name
            if not target.exists():
                shutil.copy2(source, str(target))
            assets.append({'file': '%s/%s' % (place, target.name), 'source': source, 'kind': entry['kind'],
                           'bytes': target.stat().st_size, 'sha256': file_hash(target)})
        mapping[entry['path']] = '%s/%s' % (place, Path(entry['path']).name)
        done += 1
    for entry in left + (checked['missing'] if blank_missing else []):
        mapping[entry['path']] = ''
    scenes = []
    single = len(staged.frames) == 1 and staged.frames[0]['frame'] is None
    for frame in staged.frames:
        told('Writing ' + frame['name'])
        text = relocate(frame['text'].read_text(encoding='utf-8'), mapping)
        # Named whole: with_suffix would take a frame's number for a suffix (frame.0001 -> frame.rdla, every frame one file).
        target = destination / (('scene' if single else 'scenes/' + frame['name']) + '.rdla')
        target.parent.mkdir(parents=True, exist_ok=True)
        if frame['payload'] is not None:
            written = scene_export.write_binary(text, frame['payload'].read_bytes(), target, staged.kind, runtime)
        elif staged.kind == 'split':
            # No geometry lists to put in an RDLB (binary geometry off, or none heavy): the RDLA alone. MoonRay's converter
            # would split it, but writes its strings unescaped: a description's newlines (the render booleans') broke
            # the RDLA it wrote ("unfinished string").
            written = scene_export.write(text, target, 'rdla', runtime)
        else:
            written = scene_export.write(text, target, staged.kind, runtime)
        scenes.append({'frame': frame['frame'], 'files': [Path(w).relative_to(destination).as_posix() for w in written],
                       'output': _output_of(text), 'rotation_keys': frame['rotation_keys']})
        done += 1
    (destination / 'output').mkdir(exist_ok=True)
    packed_runtime = None
    if include_runtime:
        told('Copying the MoonRay runtime')
        # The AVX2 runtime whole first (cpu_isa.complete: its files shared with the AVX runtime put back), so the render
        # machines have every file; where it cannot be made whole it stays behind, and render.bat renders with AVX.
        from .cpu_isa import complete
        left_out = RUNTIME_LEFT_OUT
        if (portable_root(runtime) / 'avx2').is_dir() and not complete(portable_root(runtime) / 'avx2'):
            left_out = tuple(RUNTIME_LEFT_OUT) + ('avx2',)
        shutil.copytree(str(portable_root(runtime)), str(destination / 'runtime'), ignore=shutil.ignore_patterns(*left_out))
        packed_runtime = 'runtime'
        done += 1
    switches = dict(switches or {})
    _write_lines(destination / 'render.bat', render_bat(scenes, packed_runtime, mode, switches, version))
    manifest = {'format': 1, 'made': time.strftime('%Y-%m-%d %H:%M:%S'), 'kit_version': version, 'scene_format': staged.kind,
                'render_mode': mode, 'scenes': scenes, 'assets': assets,
                'missing': [Path(entry['path']).name if blank_missing else entry['path'] for entry in checked['missing']],
                'left_out': [{'file': Path(entry['path']).name, 'kind': entry['kind'], 'bytes': entry['bytes']} for entry in left],
                'runtime': {'packed': bool(include_runtime), 'source': str(runtime) if runtime else None},
                'switches': switches}
    (destination / 'manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    _write_lines(destination / 'README.txt', readme(scenes, checked, packed_runtime, staged.notices, version, left))
    told('Done')
    return destination


def _write_lines(path, text):
    """A text file for Windows (render.bat, README.txt), its lines ended as written (CRLF): written as bytes, Modo's
    Python (3.9) having no newline argument to Path.write_text."""
    Path(path).write_bytes(text.encode('utf-8'))


def _output_of(text):
    """The picture a scene writes, as its text names it (the beauty's RenderOutput)."""
    found = re.search(r'\["file_name"\]\s*=\s*"((?:[^"\\]|\\.)*)"', text)
    return unescape(found.group(1)) if found else ''


def render_bat(scenes, packed_runtime, mode, switches, version=''):
    """render.bat: from the package's folder (relative paths are read from the folder MoonRay runs in), each scene
    rendered by the runtime packed beside it or the one given as its first argument, with the Source Overrides as Modo
    set them, a frame whose picture is there already passed over (to carry on after a stop). The AVX2 build where the
    processor has it, and the AVX build in its place where the AVX2 one does not start (the user, 2026-12-19: "package
    for render should have the fallback"), as the kit goes back to it (native._isa_failure): an instruction, an image, a
    library or an entry point the computer lacks, or a library that would not start; that scene rendered again with the
    AVX build, and the ones after it too."""
    lines = ['@echo off',
             'rem Package for Render, MoonRay for Modo %s: renders this folder\'s scenes with MoonRay.' % version,
             'rem   render.bat [MoonRay for Modo runtime folder]' + ('' if packed_runtime is None else '   (the one packed beside it unless given)'),
             'setlocal',
             'cd /d "%~dp0"',
             'set "SYSPATH=%PATH%"']
    if packed_runtime is not None:
        lines.append('set "RUNTIME=%%~dp0%s"' % packed_runtime)
        lines.append('if not "%~1"=="" set "RUNTIME=%~1"')
    else:
        lines.append('set "RUNTIME=%~1"')
    lines += ['if not exist "%RUNTIME%\\moonray.exe" (',
              '  echo Give the MoonRay for Modo runtime folder: render.bat "C:\\path\\to\\runtime"',
              '  exit /b 1',
              ')',
              # The AVX build, kept to go back to.
              'set "BASE=%RUNTIME%"',
              # Probe from a baseline executable before setting the DSO and shader paths.
              'if exist "%RUNTIME%\\avx2\\modo-avx2.json" if exist "%RUNTIME%\\avx2\\moonray.exe" if exist "%RUNTIME%\\avx2\\modo_cpu_isa.exe" (',
              '  "%RUNTIME%\\avx2\\modo_cpu_isa.exe" && set "RUNTIME=%RUNTIME%\\avx2"',
              ')',
              'call :paths',
              'set "TMPDIR=%TEMP%"',
              'set "MOONRAY_MODO_CACHE=%~dp0cache"',
              'set "MODE=%s"' % mode]
    for name in sorted(switches):
        lines.append('set "%s=%s"' % (name, switches[name]))
    lines.append('if not exist output mkdir output')
    for scene in scenes:
        inputs = ' '.join('-in "%s"' % f.replace('/', '\\') for f in scene['files'] if f.endswith(('.rdla', '.rdlb')))
        keys = 'set "MOONRAY_MODO_ROTATION_KEYS=%s"' % scene.get('rotation_keys', '0')
        named = scene.get('output', '')
        output = named.replace('/', '\\')
        # The picture named exactly as the scene's outputs name it, as Modo starts MoonRay (native.arguments): without
        # -out, MoonRay writes a picture of its own too, named after the scene; with it spelt otherwise (backslashes),
        # MoonRay took it for another file and wrote it twice over the same one ("Failed to open two stage output").
        command = 'call :moonray %s%s' % (inputs, ' -out "%s"' % named if named else '')
        if output:
            # A picture there already: nothing run, and nothing to have stopped (the AVX2 probe's answer, 1 where the
            # processor lacks it, is not taken for MoonRay's).
            lines.append('if exist "%s" (echo %s is there already& cmd /c exit 0) else (%s & %s)' % (output, output, keys, command))
        else:
            lines.append(keys)
            lines.append(command)
        # Any code but 0: a crash is a negative one, which "if errorlevel 1" let through.
        lines.append('if not "%%ERRORLEVEL%%"=="0" (echo MoonRay stopped on %s & exit /b 1)' % scene['files'][0])
    lines += ['echo Done: the pictures are in the output folder.',
              'exit /b 0',
              '',
              ':paths',
              'set "PATH=%RUNTIME%;%SYSPATH%"',
              'set "REZ_MOONRAY_ROOT=%RUNTIME%"',
              'if exist "%RUNTIME%\\rdl2dso" (set "RDL2_DSO_PATH=%RUNTIME%\\rdl2dso;%RUNTIME%") else (set "RDL2_DSO_PATH=%RUNTIME%")',
              'exit /b 0',
              '',
              ':moonray',
              '"%RUNTIME%\\moonray.exe" %* -exec_mode %MODE% -info',
              'set "CODE=%ERRORLEVEL%"',
              'if "%CODE%"=="0" exit /b 0',
              'if /i "%RUNTIME%"=="%BASE%" exit /b %CODE%',
              # 0xC000001D, 0xC000007B, 0xC0000135, 0xC0000139, 0xC0000142, as cmd gives them (signed).
              'for %%%%c in (%s) do if "%%CODE%%"=="%%%%c" goto avx' % ' '.join(str(code - (1 << 32)) for code in AVX_RETRY_CODES),
              'exit /b %CODE%',
              '',
              ':avx',
              'echo The AVX2 build of MoonRay did not start on this computer: rendering with the AVX build.',
              'set "RUNTIME=%BASE%"',
              'call :paths',
              '"%RUNTIME%\\moonray.exe" %* -exec_mode %MODE% -info',
              'exit /b %ERRORLEVEL%']
    return '\r\n'.join(lines) + '\r\n'


# The exit codes after which render.bat goes back to the AVX build: as native._isa_failure's (illegal instruction,
# invalid image, DLL not found, entry point not found, DLL initialisation failed).
AVX_RETRY_CODES = (0xc000001d, 0xc000007b, 0xc0000135, 0xc0000139, 0xc0000142)

def readme(scenes, checked, packed_runtime, notices, version='', left=()):
    lines = ['Package for Render, made by MoonRay for Modo %s.' % version, '',
             'To render: double-click render.bat (or run it from a command prompt). It renders every scene of this folder',
             'with MoonRay into the output folder, from this folder, as the scenes name their files by paths relative to it.']
    if packed_runtime is None:
        lines += ['It needs the MoonRay for Modo runtime of the same kit version: give its folder as render.bat\'s argument,',
                  'render.bat "C:\\path\\to\\runtime". A stock MoonRay lacks the kit\'s own classes and Source Overrides.']
    else:
        lines += ['The MoonRay runtime is packed in the runtime folder; render.bat uses it.']
    lines += ['', 'Scenes: %d. Files: %d in assets, %s (manifest.json lists each, its source and its SHA-256).' % (
        len(scenes), sum(len(e['files']) for e in checked['found']), megabytes(sum(e['bytes'] for e in checked['found'])))]
    if left:
        lines += ['', 'Left out (the scenes name them by an empty path): %d %s, %s.' % (
            len(left), ', '.join(sorted({e['kind'].lower() for e in left})), megabytes(sum(e['bytes'] for e in left)))]
    if checked['missing']:
        lines += ['', 'Missing when it was packed (the scenes render without them):']
        lines += ['  ' + entry['path'] for entry in checked['missing']]
    lines += ['', 'The pictures are MoonRay\'s own, linear: the denoiser and Modo\'s display transform are applied in Modo,',
              'after a render, and are not part of this package.']
    if notices:
        lines += ['', 'Scene notices when it was packed:'] + ['  ' + n for n in notices]
    return '\r\n'.join(lines) + '\r\n'


def switches_now(runtime):
    """Capture the source overrides and the XPU scheduling choice for render.bat."""
    from . import native
    env = native.environment(runtime)
    switches = {k: v for k, v in env.items() if k.startswith('MOONRAY_MODO_') and v in ('0', '1')
                and k != 'MOONRAY_MODO_ROTATION_KEYS'}
    switches['MOONRAY_MODO_XPU_SCHEDULING'] = native.scheduling_value(env.get('MOONRAY_MODO_XPU_SCHEDULING'))
    return switches
