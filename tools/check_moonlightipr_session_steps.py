# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A drag's step laid over the scene the MoonLightIPR session holds (moonlightipr_steps) gives the picture that scene gives packed whole with
things elsewhere, bit for bit: the camera, objects, instances and lights moved, and put back; and Render Booleans, whose cut faces change with them
and come and go. So are meshes that something bends, given their points alone, but for the last bit of each (the card adds them up in an order of its
own). A step of another scene is refused and the session goes on. Run outside Modo; needs a graphics card. MOONLIGHTIPR_SESSION names
another build's folder, SDF_BAKE a sdf_bake.exe where the kit here has none (without either, no booleans are tried)."""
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


def cutters(before):
    """A scene with a ball cut out of what it reaches, and a drag of it: {what: a step's scene}. None without the program that cuts."""
    from moonray_modo import render_booleans
    if os.environ.get('SDF_BAKE'):
        render_booleans.baker = lambda: pathlib.Path(os.environ['SDF_BAKE'])
    try:
        if not pathlib.Path(render_booleans.baker()).is_file():
            return None
    except ValueError:
        return None
    points, faces = fixture.ball()
    solid = [mesh for mesh in before['meshes'] if mesh['identity'] != 'ground'] + [
        {'name': 'Egg', 'identity': 'egg', 'vertices': points, 'faces': faces, 'material': 'red', 'matrix': fixture.placed(1.0, 1, 2.2, .7)}]
    ground = [mesh for mesh in before['meshes'] if mesh['identity'] == 'ground']
    held = [mesh for mesh in solid if 'instances' not in mesh]
    where = [mesh['matrix'][12:15] for mesh in held]

    def cut(x, y, z, moved=None):
        scene = dict(before, meshes=[dict(mesh, **moved.get(mesh['identity'], {})) if moved else mesh for mesh in solid], render_booleans=[
            {'identity': 'cutter', 'name': 'Cutter', 'shape': 0, 'radius': .8, 'height': 1.0, 'local_shader': False, 'hollow': False,
             'matrix': fixture.placed(x, y, z)}])
        render_booleans.place(scene, [])
        # (The ground lets every part stand on it, and is no part itself.)
        return dict(scene, meshes=ground + scene['meshes'])
    (ax, ay, az), (bx, by, bz) = where
    first = cut(ax + .3, ay + .6, az + .7)
    shifted = {held[0]['identity']: {'matrix': held[0]['matrix'][:12] + [ax + .3, ay, az, 1]}}
    return first, {'a cutter': cut(ax + .1, ay + .7, az + .7), 'a cutter in another part': cut(bx - .2, by + .5, bz + .5),
                   'a part that is cut': cut(ax + .3, ay + .6, az + .7, shifted), 'a cutter that reaches nothing': cut(ax, ay + 40.0, az), 'the cutter put back': first}


def waves(path):
    """An image of heights, waves both ways, written there."""
    import math
    import struct
    import zlib
    side = 64
    rows = b''.join(b'\0' + b''.join(bytes([int(127.5 + 127.4 * math.sin(x * math.tau * 3 / side) * math.cos(y * math.tau * 2 / side))] * 3) for x in range(side)) for y in range(side))
    chunk = lambda kind, data: struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data) & 0xffffffff)
    path.write_bytes(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', side, side, 8, 2, 0, 0, 0)) + chunk(b'IDAT', zlib.compress(rows, 6)) + chunk(b'IEND', b''))
    return str(path)


def joints(before, heights):
    """A scene with meshes that something bends, a cage, one of them displaced by an image (heights), one smooth all over and one with edges, and a drag of
    it: {what: a step's scene}."""
    import math
    points, faces = fixture.ball()
    quads = [[0, 1, 2, 3], [5, 4, 7, 6], [1, 5, 6, 2], [4, 0, 3, 7], [3, 2, 6, 7], [4, 5, 1, 0]]
    box = [[-.5, -.9, .5], [.5, -.9, .5], [.5, .9, .5], [-.5, .9, .5], [-.5, -.9, -.5], [.5, -.9, -.5], [.5, .9, -.5], [-.5, .9, -.5]]
    parts = [{'name': 'Arm', 'identity': 'arm', 'source_item': 'arm', 'vertices': box, 'faces': quads, 'material': 'red', 'subdivision': True, 'subdivision_level': 3,
              'creases': [(0, 1, 2.0), (1, 2, 1.5)], 'matrix': fixture.placed(-1.6, 1, .4)},
             {'name': 'Body', 'identity': 'body', 'source_item': 'body', 'vertices': points, 'faces': faces, 'material': 'red', 'matrix': fixture.placed(0, 1, 1.4, .8)},
             {'name': 'Box', 'identity': 'box', 'source_item': 'box', 'vertices': box, 'faces': quads, 'material': 'red', 'material_smoothing': {'red': math.radians(40)},
              'matrix': fixture.placed(1.7, .9, .6, .9)},
             {'name': 'Scales', 'identity': 'scales', 'source_item': 'scales', 'vertices': box, 'faces': quads, 'material': 'scaly', 'subdivision': True, 'subdivision_level': 2,
              'uvs': [(0, 0), (1, 0), (1, 1), (0, 1)] * 6, 'matrix': fixture.placed(.4, 1, -1.6, 1.1)}]
    scaly = {'color': [.3, .5, .2], 'roughness': .7, 'textures': {'displace': {'kind': 'image', 'file': heights}}, 'displacement_distance': .12}
    first = dict(before, meshes=[mesh for mesh in before['meshes'] if mesh['identity'] == 'ground'] + parts, _posed=['arm', 'body', 'box', 'scales'],
                 materials=dict(before['materials'], scaly=scaly))

    def bent(by, which=('arm', 'body', 'box', 'scales'), moved=None):
        def pose(p):
            turn = by * p[1]
            return [p[0] * math.cos(turn) - p[2] * math.sin(turn), p[1] + .2 * by * p[0], p[0] * math.sin(turn) + p[2] * math.cos(turn)]
        return dict(first, meshes=[dict(mesh, vertices=[pose(p) for p in mesh['vertices']], **(moved or {})) if mesh['identity'] in which else mesh for mesh in first['meshes']])
    return first, {'four meshes bent': bent(.5), 'further': bent(-.8), 'the cage alone': bent(.7, ('arm',)), 'the displaced one alone': bent(.9, ('scales',)), 'one bent and moved': bent(.6, ('body',), {'matrix': fixture.placed(.2, 1.4, 1.2, .8)}),
                   'the poses put back': first}


def alike(one, other):
    """How many pixels in a hundred of two pictures are apart by more than a hundredth, and the mean of how far all are."""
    from array import array
    a, b = array('f', bytes(one)), array('f', bytes(other))
    far = [abs(x - y) for x, y in zip(a, b)]
    return 100.0 * sum(1 for v in far if v > .01) / len(far), sum(far) / len(far)


def main():
    own = os.environ.get('MOONLIGHTIPR_SESSION')
    if own:
        popen = fixture.subprocess.Popen
        # (The session's alone: sdf_bake.exe is started here too.)
        fixture.subprocess.Popen = lambda args, **more: popen(
            [str(pathlib.Path(own) / pathlib.Path(a).name) for a in args] if pathlib.Path(args[0]).name.startswith('moonlightipr') else args, **more)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        session = fixture.Session(pathlib.Path(folder))
        said = lambda line, beside=b'': (session.process.stdin.write((line + '\n').encode() + beside), session.process.stdin.flush())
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
        def compare(steps, keys):
            for name, scene in steps.items():
                session.send(moonlightipr_scene.pack(dict(scene, _drag=True), *SIZE, environment=0, known=keys, samples=1)[0])
                result = session.wait()
                assert result['event'] == 'DONE', name
                same = result['pixels'] == whole[name][0]
                print('%-30s %s; the step\'s picture after %.1f ms' % (name, 'the same picture' if same else 'ANOTHER PICTURE', whole[name][1]), flush=True)
                if not same:
                    if os.environ.get('KEEP_PICTURES'):
                        for kind, pixels in (('step', whole[name][0]), ('whole', result['pixels'])):
                            pathlib.Path(os.environ['KEEP_PICTURES'], '%s-%s.f32' % (name.replace(' ', '-'), kind)).write_bytes(bytes(pixels))
                    raise SystemExit(1)
        compare(steps, keys)
        booleans = cutters(before)
        if booleans is None:
            print('Render Booleans not tried: no sdf_bake.exe here (SDF_BAKE)')
        else:
            first, steps = booleans
            placed = moonlightipr_steps.Placed(first, 0, None)
            payload, keys, _ = moonlightipr_scene.pack(first, *SIZE, environment=0, samples=16, placed=placed)
            session.send(payload)
            assert session.wait()['event'] == 'DONE'
            placed.id = session.generation
            for name, scene in steps.items():
                told = moonlightipr_steps.step(placed, dict(scene, _drag=True), *SIZE, 0, 1, True, None, cuts=True)
                assert told is not None, name + ' is no step'
                assert (moonlightipr_steps.CUTS in told) == (name != 'the cutter put back'), name
                session.generation += 1
                began = time.perf_counter()
                said('step %d modo-cuts-v1 %d %d' % (session.generation, placed.id, len(told)), told)
                result = session.wait()
                assert result['event'] == 'DONE', name
                whole[name] = result['pixels'], 1000 * (result['first'] - began)
            assert len({bytes(whole[name][0]) for name in steps}) == len(steps), 'a step shows what another does'
            compare(steps, keys)
        first, steps = joints(before, waves(pathlib.Path(folder) / 'waves.png'))
        placed = moonlightipr_steps.Placed(first, 0, None)
        payload, keys, _ = moonlightipr_scene.pack(first, *SIZE, environment=0, samples=16, placed=placed)
        assert sorted(placed.bends) == ['arm', 'body', 'box', 'scales'], placed.bends
        session.send(payload)
        assert session.wait()['event'] == 'DONE'
        placed.id = session.generation
        for name, scene in steps.items():
            told = moonlightipr_steps.step(placed, dict(scene, _drag=True), *SIZE, 0, 1, True, None, cuts=True, poses=True)
            assert told is not None, name + ' is no step'
            assert (moonlightipr_steps.POSES in told) == (name != 'the poses put back'), name
            session.generation += 1
            began = time.perf_counter()
            said('step %d modo-cuts-v1 %d %d' % (session.generation, placed.id, len(told)), told)
            result = session.wait()
            assert result['event'] == 'DONE', name
            whole[name] = result['pixels'], 1000 * (result['first'] - began)
        assert len({bytes(whole[name][0]) for name in steps}) == len(steps), 'a step shows what another does'
        for name, scene in steps.items():
            # (Packed whole with nothing bent, so that the session makes each pose's surface as any mesh's.)
            scene = {key: value for key, value in scene.items() if key != '_posed'}
            session.send(moonlightipr_scene.pack(dict(scene, _drag=True), *SIZE, environment=0, known=(), samples=1)[0])
            result = session.wait()
            assert result['event'] == 'DONE', name
            many, mean = alike(result['pixels'], whole[name][0])
            print('%-30s %.3f %% of it apart by a hundredth, %.6f on average; the step\'s picture after %.1f ms' % (name, many, mean, whole[name][1]), flush=True)
            if many > .3 or mean > 2e-3:
                raise SystemExit(1)
        session.process.kill()
        session.process.wait(10)


if __name__ == '__main__':
    main()
