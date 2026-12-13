# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""tools/time_xpu2_start.py <folder> [seconds]: XPU2's start on an exported scene (probe_cl_scene_export_xpu2.py): launched as the installed kit's preview launches it
(native.environment + xpu2_environment, native.arguments with the binary scene), every line it prints stamped with the
seconds since launch, into <folder>/xpu2-start.log (its output only). Stopped after the time given."""
import os, subprocess, sys, threading, time, types
from pathlib import Path
KIT = Path(os.environ['APPDATA']) / 'Luxology/Kits/MoonRayForModo'
for name in ('modo', 'lx', 'lxifc', 'lxu'):
    sys.modules.setdefault(name, types.ModuleType(name))
sys.path.insert(0, str(KIT / 'python'))
from moonray_modo import native  # noqa: E402
folder = Path(sys.argv[1])
limit = float(sys.argv[2]) if len(sys.argv) > 2 else 240.0
runtime = native.default_runtime()
env = dict(os.environ)
env.update(native.environment(runtime))
env.update(native.xpu2_environment(runtime))
# As persistent._launch sets them for a preview session.
session = folder / 'session'
session.mkdir(exist_ok=True)
env.update({'MOONRAY_MODO_BUCKETS': '1', 'MOONRAY_MODO_BUCKET_SIZE': '0', 'MOONRAY_MODO_SHARED': '1',
            'MOONRAY_MODO_SESSION': str(session), 'MOONRAY_MODO_HOST': str(os.getpid()), 'MOONRAY_MODO_GENERATION': '1'})
args = native.arguments(folder / 'scene.rdla', folder / 'main.exr', 0, 'xpu')
args[2:2] = ['-in', str(folder / 'scene.rdlb')]
exe = native.xpu2_runtime() / 'moonray_xpu2.exe'
start = time.monotonic()
process = subprocess.Popen([str(exe)] + [str(a) for a in args], cwd=str(folder), env=env, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, creationflags=0x08000000)
lines = []


def read():
    for raw in process.stdout:
        lines.append('%8.2f  %s' % (time.monotonic() - start, raw.decode('utf-8', 'replace').rstrip()))


reader = threading.Thread(target=read, daemon=True)
reader.start()
try:
    process.wait(timeout=limit)
except subprocess.TimeoutExpired:
    process.kill()
    lines.append('%8.2f  (stopped after %.0f s)' % (time.monotonic() - start, limit))
reader.join(5)
(folder / 'xpu2-start.log').write_text('\n'.join(lines), encoding='utf-8')
print('exit', process.returncode, 'lines', len(lines), 'wall %.1f s' % (time.monotonic() - start))
