# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Render MoonLightIPR scene packs (.mls, packed in Modo by a probe) with the session outside Modo, each to the end of its
samples: render_moonlightipr_packs.py <width> <height> <pack.mls> [...]. Writes <pack>.pfm (linear, as the session
sends it) beside each, and prints the seconds each took."""
import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import check_moonlightipr_session as fixture  # noqa: E402


def main():
    width, height = int(sys.argv[1]), int(sys.argv[2])
    fixture.WIDTH, fixture.HEIGHT = width, height
    packs = [pathlib.Path(p) for p in sys.argv[3:]]
    session = fixture.Session(packs[0].parent)
    try:
        for pack in packs:
            began = time.perf_counter()
            session.send(pack.read_bytes())
            result = session.wait()
            if result['event'] != 'DONE' or result['pixels'] is None:
                raise SystemExit('%s: the session did not finish it (%s)' % (pack.name, result['event']))
            pack.with_suffix('.pfm').write_bytes(('PF\n%d %d\n-1.0\n' % (width, height)).encode() + result['pixels'])
            print('%s: %.1f s, %s samples' % (pack.name, time.perf_counter() - began, result.get('samples')))
    finally:
        session.process.kill()


if __name__ == '__main__':
    main()
