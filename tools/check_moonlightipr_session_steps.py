# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A drag's step laid over the scene the MoonLightIPR session holds (moonlightipr_steps) gives the picture that scene gives packed whole with
things elsewhere, bit for bit: the camera, objects, instances and lights moved, and put back. A step of another scene is refused and the session
goes on. Run outside Modo; needs a graphics card. MOONLIGHTIPR_SESSION names another build's folder."""
import os
import pathlib
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import check_moonlightipr_session as fixture  # noqa: E402
from moonray_modo import moonlightipr_scene, moonlightipr_steps  # noqa: E402

SIZE = fixture.WIDTH, fixture.HEIGHT


def main():
    own = os.environ.get('MOONLIGHTIPR_SESSION')
    if own:
        popen = fixture.subprocess.Popen
        fixture.subprocess.Popen = lambda args, **more: popen([str(pathlib.Path(own) / pathlib.Path(a).name) for a in args], **more)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        session = fixture.Session(pathlib.Path(folder))
        said = lambda line: (session.process.stdin.write((line + '\n').encode()), session.process.stdin.flush())
        before = dict(fixture.snapshot(), lights=fixture.snapshot().get('lights') or [
            {'identity': 'key', 'name': 'Key', 'kind': 'RectLight', 'color': [1, .9, .8], 'intensity': 5.0, 'matrix': fixture.placed(2, 5, 2), 'width': 1.0, 'height': .5}])
        placed = moonlightipr_steps.Placed(before, 0, None)
        payload, keys, _ = moonlightipr_scene.pack(before, *SIZE, environment=0, samples=16, placed=placed)
        session.send(payload)
        assert session.wait()['event'] == 'DONE'
        placed.id = session.generation
        shift = lambda matrix, x: matrix[:12] + [matrix[12] + x] + matrix[13:]
        camera = dict(before['camera'], matrix=fixture.look_at([2, 3, 7], [0, .9, 0]))
        steps = {
            'the camera': dict(before, camera=camera),
            'an object': dict(before, meshes=[dict(m, matrix=shift(list(m.get('matrix') or fixture.placed(0, 0, 0)), .7)) if n == 1 and 'instances' not in m else m
                                              for n, m in enumerate(before['meshes'])]),
            'the lights': dict(before, camera=camera, lights=[dict(light, matrix=shift(list(light['matrix']), 1.5)) for light in before['lights']]),
            'all of it put back': dict(before),
        }
        whole = {}
        for name, scene in steps.items():
            told = moonlightipr_steps.step(placed, dict(scene, _drag=True), *SIZE, 0, 1, True, None)
            assert told is not None, name + ' is no step'
            session.generation += 1
            began = time.perf_counter()
            said('step %d modo-step-v1 %d %s' % (session.generation, placed.id, told.hex()))
            result = session.wait()
            assert result['event'] == 'DONE', name
            whole[name] = result['pixels'], 1000 * (result['first'] - began)
        # A step of a scene that is not the one loaded is refused, and the next scene is taken.
        session.generation += 1
        said('step %d modo-step-v1 %d %s' % (session.generation, placed.id + 100, told.hex()))
        assert session.wait()['event'] == 'FAILED'
        for name, scene in steps.items():
            session.send(moonlightipr_scene.pack(dict(scene, _drag=True), *SIZE, environment=0, known=keys, samples=1)[0])
            result = session.wait()
            assert result['event'] == 'DONE', name
            same = result['pixels'] == whole[name][0]
            print('%-20s %s; the step\'s picture after %.1f ms' % (name, 'the same picture' if same else 'ANOTHER PICTURE', whole[name][1]), flush=True)
            if not same:
                raise SystemExit(1)
        session.process.kill()
        session.process.wait(10)


if __name__ == '__main__':
    main()
