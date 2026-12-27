# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Motion sub-samples in MoonLightIPR (the kit's motion_steps.py, form 'p'): a part whose way over the shutter its two ends and
the frame do not tell, blurred in one picture, against the mean of still pictures of it at even moments of the same way. The
parts and their ways are check_motion_steps.py's; which of them are given moments is the kit's own choice (motion_steps.follow).

    python tools/check_moonlightipr_steps.py <folder with moonlightipr_session.exe and its kernels> [out folder] [--only name]

Exits 1 where a picture is further from the stills than noise."""
import argparse
import math
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'kit/MoonRayForModo/python')]
import check_motion_steps as parts  # noqa: E402
from moonray_modo import moonlightipr_scene, motion, motion_steps  # noqa: E402
from moonray_modo.shared_image import receive  # noqa: E402

SIZE, STILLS, FRAME = parts.SIZE, 64, 0.5
CAMERA = {'identity': 'camera', 'matrix': [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 6, 1], 'focal_mm': 45.0, 'film_mm': 24.0}
# MoonLightIPR splits no subdivision surface by itself, and smooths by the mesh's own flag.
CASES = {name: case for name, case in parts.CASES.items() if case[0] not in ('subdivision', 'copy')}


def snapshot(name, u):
    """The part where it stands at u of the shutter, as the kit reads a scene."""
    kind, way, told = CASES[name]
    x, y, z = 0.6, 0.8, 0.25
    mesh = {'name': 'Part', 'identity': 'part|grey|0', 'source_item': 'part', 'material': 'grey', 'smooth': kind == 'smooth',
            'vertices': [[-x, -y, z], [x, -y, z], [x, y, z], [-x, y, z], [-x, -y, -z], [x, -y, -z], [x, y, -z], [-x, y, -z]],
            'faces': [[0, 1, 2, 3], [5, 4, 7, 6], [1, 5, 6, 2], [4, 0, 3, 7], [3, 2, 6, 7], [4, 5, 1, 0]]}
    if kind == 'list':
        mesh.update(instances=[parts.turned('y', 25, (-1.3, 0.0, 0.0), (0.6,) * 3), way(u)], instance_ids=['beside|-1', 'part|-1'])
    else:
        mesh['matrix'] = way(u)
    return {'camera': dict(CAMERA), 'meshes': [mesh], 'materials': {'grey': {'color': [0.5, 0.5, 0.5], 'roughness': 1.0, 'specular': [0.0, 0.0, 0.0]}},
            'lights': [{'kind': 'DistantLight', 'identity': 'sun', 'name': 'Sun', 'color': [1, 1, 1], 'intensity': 3.0, 'angle': 20.0, 'matrix': parts.turned('y', 65)}]}


def blurred(name):
    scene = snapshot(name, FRAME)
    motion.apply_motion(scene, snapshot(name, 0.0), snapshot(name, 1.0), [-.25, .25])
    beside = parts.turned('y', 25, (-1.3, 0.0, 0.0), (0.6,) * 3)
    motion_steps.follow(scene, lambda item, share: CASES[name][1](share) if item == 'part' else beside, FRAME)
    return scene


class Session:
    def __init__(self, folder, out):
        env = dict(os.environ, PATH=str(folder) + os.pathsep + os.environ.get('PATH', ''), MOONLIGHTIPR_PACE='0')
        self.out, self.generation, self.known = out, 0, set()
        self.process = subprocess.Popen([str(folder / 'moonlightipr_session.exe'), str(folder / 'MoonLightIPRKernel.ptx')], stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, creationflags=subprocess.CREATE_NO_WINDOW)

    def render(self, scene, samples):
        self.generation += 1
        # Every sample asked for, and none smoothed: a denoised picture is not the mean of others.
        payload, keys, _ = moonlightipr_scene.pack(dict(scene, _flat_out=True), SIZE, SIZE, 0.05, samples=samples, known=self.known, denoise=False)
        path = self.out / ('%d.mls' % self.generation)
        path.write_bytes(payload)
        self.process.stdin.write(('scene %d %s\n' % (self.generation, path)).encode())
        self.process.stdin.flush()
        pixels, said = None, []
        for raw in self.process.stdout:
            line = raw.decode('utf-8', 'replace').strip()
            if line.startswith('@@MODO_SHARED '):
                generation, _, width, height, data = receive(line, self.process.pid)
                if generation == self.generation and (width, height) == (SIZE, SIZE) and len(data) == SIZE * SIZE * 12:
                    pixels = data
            elif line.startswith('@@MODO_SESSION '):
                words = line.split()
                if words[1] == 'DONE' and int(words[2]) == self.generation:
                    break
                if words[1] == 'FAILED':
                    raise SystemExit('MoonLightIPR refused the scene: ' + ' '.join(said + [line])[-600:])
            else:
                said.append(line)
        path.unlink()
        if pixels is None:
            raise SystemExit('No picture: ' + ' '.join(said)[-600:])
        self.known = keys
        (self.out / ('%d.pfm' % self.generation)).write_bytes(b'PF\n%d %d\n-1.0\n' % (SIZE, SIZE) + pixels)
        return parts.blocks(memoryview(pixels).cast('f'))


def main():
    options = argparse.ArgumentParser()
    options.add_argument('folder', type=Path)
    options.add_argument('out', type=Path, nargs='?')
    options.add_argument('--only', action='append')
    given = options.parse_args()
    out = (given.out or Path(tempfile.mkdtemp(prefix='moonlightipr-steps-'))).resolve()
    out.mkdir(parents=True, exist_ok=True)
    session, failed = Session(given.folder.resolve(), out), 0
    try:
        for name in given.only or CASES:
            stills = [session.render(snapshot(name, (k + 0.5) / STILLS), 16) for k in range(STILLS)]
            truth = [math.fsum(column) / STILLS for column in zip(*stills)]
            scene = blurred(name)
            mesh = scene['meshes'][0]
            stepped = bool(mesh.get('matrix_steps') or mesh.get('instances_steps'))
            with_them = parts.apart(truth, session.render(scene, 1024))
            for key in ('matrix_steps', 'instances_steps'):
                mesh.pop(key, None)
            without = parts.apart(truth, session.render(scene, 1024)) if stepped else None
            told = CASES[name][2]
            right = with_them < parts.NEAR and stepped != told
            failed += not right
            print('%-28s %.4f from the stills%s%s' % (name, with_them, ', without its moments %.4f' % without if stepped else ', given no moments', '' if right else '   WRONG'), flush=True)
    finally:
        session.process.stdin.close()
        try:
            session.process.wait(15)
        except subprocess.TimeoutExpired:
            session.process.kill()
    print('%s (%s)' % ('FAILED: %d' % failed if failed else 'all as it should be', out))
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
