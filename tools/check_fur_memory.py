# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""What fur costs in memory: grow N fibres (curly, 13 points each) with the native grower and render them with MoonRay
at one sample, measuring each program's peak memory, from which fur_native.POINT_BYTES and MEMORY_KEPT were set
(2026-12-17: about 75 bytes a point above a fixed 6.5 GB rendering, 16 bytes a point growing).

Usage: check_fur_memory.py [--runtime FOLDER] N [N ...]
It checks the memory free before each step and stops under 24 GB, and stops a program that brings it under 16 GB:
start small (100000), then go up."""
import ctypes
import ctypes.wintypes as wt
import pathlib
import subprocess
import sys
import time
import hashlib
import struct

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import fur, fur_native, native  # noqa: E402

args = sys.argv[1:]
RUNTIME = ROOT / 'dist/personal-kit/Luxology/Kits/MoonRayForModo/runtime'
if args[:1] == ['--runtime']:
    RUNTIME, args = pathlib.Path(args[1]), args[2:]
BUILT = ROOT / 'build/native-avx/bin/modo_fur_grow.exe'
WORK = ROOT / 'test-results/fur-memory'
WORK.mkdir(parents=True, exist_ok=True)
fur_native.program = lambda runtime=None: BUILT
fur_native.folder = lambda: WORK


class Status(ctypes.Structure):
    _fields_ = [('dwLength', wt.DWORD), ('dwMemoryLoad', wt.DWORD), ('ullTotalPhys', ctypes.c_ulonglong), ('ullAvailPhys', ctypes.c_ulonglong),
                ('ullTotalPageFile', ctypes.c_ulonglong), ('ullAvailPageFile', ctypes.c_ulonglong), ('ullTotalVirtual', ctypes.c_ulonglong),
                ('ullAvailVirtual', ctypes.c_ulonglong), ('ullAvailExtendedVirtual', ctypes.c_ulonglong)]


def free_gb():
    s = Status()
    s.dwLength = ctypes.sizeof(s)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s))
    return s.ullAvailPhys / 2**30


class Counters(ctypes.Structure):
    _fields_ = [('cb', wt.DWORD), ('PageFaultCount', wt.DWORD), ('PeakWorkingSetSize', ctypes.c_size_t), ('WorkingSetSize', ctypes.c_size_t),
                ('QuotaPeakPagedPoolUsage', ctypes.c_size_t), ('QuotaPagedPoolUsage', ctypes.c_size_t), ('QuotaPeakNonPagedPoolUsage', ctypes.c_size_t),
                ('QuotaNonPagedPoolUsage', ctypes.c_size_t), ('PagefileUsage', ctypes.c_size_t), ('PeakPagefileUsage', ctypes.c_size_t)]


def run(command, env, limit_gb):
    """Run, watching free RAM (killed if it falls under limit_gb); returns (seconds, peak GB of private memory)."""
    start = time.time()
    proc = subprocess.Popen(command, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    handle = ctypes.windll.kernel32.OpenProcess(0x1000 | 0x0400 | 0x0010, False, proc.pid)
    while proc.poll() is None:
        if free_gb() < limit_gb:
            proc.kill()
            proc.wait()
            raise SystemExit('stopped: free RAM fell under %.0f GB' % limit_gb)
        time.sleep(.2)
    c = Counters()
    c.cb = ctypes.sizeof(c)
    ctypes.windll.psapi.GetProcessMemoryInfo(handle, ctypes.byref(c), c.cb)
    ctypes.windll.kernel32.CloseHandle(handle)
    return time.time() - start, c.PeakPagefileUsage / 2**30, proc.returncode


FLOOR = [((0, 0, 0), (1, 0, 0), (1, 0, 1), (0, 1, 0), (0, 1, 0), (0, 1, 0)), ((0, 0, 0), (1, 0, 1), (0, 0, 1), (0, 1, 0), (0, 1, 0), (0, 1, 0))]
SCENE = '''local camera = PerspectiveCamera("/c") {
  ["node_xform"] = Mat4(1, 0, 0, 0, 0, 0.9701425, 0.2425356, 0, 0, -0.2425356, 0.9701425, 0, 0.5, 0.6, 2.5, 1),
  ["focal"] = 50, ["film_width_aperture"] = 36, ["near"] = 0.001,
}
local lights = {}
table.insert(lights, EnvLight("/env") { ["intensity"] = 1 })
local lightSet = LightSet("/ls")(lights)
local material = UsdPreviewSurface("/m") { ["diffuseColor"] = Rgb(0.6, 0.4, 0.2), ["roughness"] = 0.4 }
local fur = ModoFurGeometry("/fur") { ["file"] = "%s" }
GeometrySet("/gs")({fur})
local layer = Layer("/layer")({{fur, "", material, lightSet}})
SceneVariables { ["camera"] = camera, ["layer"] = layer, ["image_width"] = 256, ["image_height"] = 256, ["pixel_samples"] = 1 }
'''

for wanted in (int(a) for a in args):
    before = free_gb()
    if before < 24:
        raise SystemExit('free RAM %.1f GB: not starting %d' % (before, wanted))
    held = dict(fur.CHANNELS, dist=1.0 / wanted ** .5, curls=.3)
    asked = fur_native.request(FLOOR, held, None, [0, 0])
    prefix = WORK / hashlib.sha1(asked).hexdigest()
    source = WORK / 'in.bin'
    source.write_bytes(asked)
    grow_s, grow_gb, code = run([str(BUILT), str(source), str(prefix)], native.environment(RUNTIME), 16)
    mfc = pathlib.Path(str(prefix) + '.0.mfc')
    points = struct.unpack_from('<IQ', mfc.read_bytes()[:24], 4)[1]
    scene = WORK / 'fur.rdla'
    scene.write_text(SCENE % str(mfc).replace('\\', '/'))
    render_s, render_gb, rcode = run([str(RUNTIME / 'moonray.exe'), '-in', str(scene), '-out', str(WORK / 'fur.exr'), '-exec_mode', 'scalar'],
                                     native.environment(RUNTIME), 16)
    print('%9d fibres %11d points | grow %.2f s %.2f GB (exit %d) | render %.1f s %.2f GB (exit %d) = %.0f bytes a point | free %.1f GB'
          % (wanted, points, grow_s, grow_gb, code, render_s, render_gb, rcode, render_gb * 2**30 / max(1, points), before), flush=True)
