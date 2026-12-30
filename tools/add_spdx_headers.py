"""SPDX headers for MoonRayForModo's own technologies, under the Apache License 2.0 from release 0.6 (it was MIT).

Each tracked source file of MoonLightIPR (moonlightipr/), XPU2 with XPU2 Rhea's session and Rhizome (xpu2/), Rhea
(rhea/), the kit (kit/), the plugin's MoonRay shaders and geometry (native-port/), its Modo plugin (native-modo/), the
tools (tools/) and the tests (tests/) gets, at its top, the licence's identifier and the copyright line, in the file's
own comment style. A Python file's shebang, its coding line and Modo's "# python" first line stay first. Third-party code
(OpenQMC, the NVRTC standard headers, the vendored OIIO headers) keeps its own licence and is left alone, as is any
file that has an SPDX line already. Each file keeps its line endings. Running it again changes nothing.

    python tools/add_spdx_headers.py [--check]

--check: list the files without a header and exit 1 if there are any (for tests)."""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COPYRIGHT = 'Copyright 2026 Raphael Tobar'
IDENTIFIER = 'SPDX-License-Identifier: Apache-2.0'
FOLDERS = ('moonlightipr/', 'xpu2/', 'rhea/', 'kit/', 'native-port/', 'native-modo/', 'vintage/', 'rainbow/', 'rounding/',
           'booleans/', 'tools/', 'tests/')
FILES = ('kit/MoonRayForModo/python/moonray_modo/rhizome_window.py',)
SKIP = ('moonlightipr/third_party/', 'xpu2/interactive/vendor/')
SLASHES = {'.cu', '.cuh', '.h', '.hpp', '.c', '.cc', '.cpp', '.inc', '.ispc', '.isph'}
HASHES = {'.py', '.cmake', '.ps1', '.sh'}


def style(path):
    if path.suffix.lower() in SLASHES:
        return '// '
    if path.suffix.lower() in HASHES or path.name == 'CMakeLists.txt':
        return '# '
    return None


def candidates():
    tracked = subprocess.run(['git', '-C', str(ROOT), 'ls-files'], capture_output=True, text=True, check=True).stdout.split('\n')
    for name in tracked:
        if not name or name.startswith(SKIP):
            continue
        if name.startswith(FOLDERS) or name in FILES:
            path = ROOT / name
            if path.is_file() and style(path):
                yield path


def headed(text):
    return 'SPDX-License-Identifier' in text[:2000]


def add(path):
    raw = path.read_bytes()
    try:
        text = raw.decode('utf-8')
    except UnicodeDecodeError:
        return False
    if headed(text):
        return False
    bom = text.startswith('﻿')
    if bom:
        text = text[1:]   # put back first, ahead of the header
    ending = '\r\n' if '\r\n' in text else '\n'
    lines = text.split(ending)
    mark = style(path)
    at = 0
    if mark == '# ':
        # A shebang, a coding line and Modo's "# python" stay where Python and Modo look for them.
        while at < len(lines) and at < 2 and (lines[at].startswith('#!') or lines[at].strip() == '# python'
                                             or ('coding' in lines[at] and lines[at].startswith('#'))):
            at += 1
    header = [mark + IDENTIFIER, mark + COPYRIGHT]
    lines[at:at] = header
    path.write_bytes((('﻿' if bom else '') + ending.join(lines)).encode('utf-8'))
    return True


def main(argv):
    if '--check' in argv:
        missing = [str(p.relative_to(ROOT)) for p in candidates() if not headed(p.read_text(encoding='utf-8', errors='replace'))]
        print('\n'.join(missing) or 'every file has its SPDX header')
        return 1 if missing else 0
    changed = [p for p in candidates() if add(p)]
    print('headers added to %d files' % len(changed))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
