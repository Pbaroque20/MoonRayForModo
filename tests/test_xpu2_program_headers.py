# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""What XPU2's graphics card programs are made of (build_async.HEADERS, build_session.PROGRAM_SOURCES): every file they include
is listed, and nothing they do not. A header left out is not handed to NVRTC, which then takes whatever file of that name lies
where the build was started (another checkout's), and a change to it goes unnoticed; one too many has the programs, a quarter of an
hour of work, made again for a change to the host's code alone (both found on 2026-12-26)."""
import ast
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / 'xpu2/interactive'


def named(path, wanted, known=None):
    """A tuple of file names a build script sets, without running it: strings, and sums of tuples set before it."""
    known = dict(known or {})
    for node in ast.parse(path.read_text(encoding='utf-8')).body:
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            try:
                known[node.targets[0].id] = value(node.value, known)
            except ValueError:
                pass
    return {name: known[name] for name in wanted}


def value(node, known):
    if isinstance(node, ast.Tuple) and all(isinstance(e, ast.Constant) for e in node.elts):
        return tuple(e.value for e in node.elts)
    if isinstance(node, ast.Name) and node.id in known:
        return known[node.id]
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return value(node.left, known) + value(node.right, known)
    raise ValueError(node)


def included(path):
    """The files a source includes by a name in quotes, and theirs: beside the one that names it, or in XPU2's folder or Rhea's."""
    found, todo = set(), [path]
    while todo:
        held = todo.pop()
        for name in re.findall(r'^\s*#\s*include\s*"([^"]+)"', held.read_text(encoding='utf-8'), re.M):
            for folder in (held.parent, HERE, ROOT / 'rhea'):
                file = (folder / name).resolve()
                if file.is_file():
                    break
            else:
                raise AssertionError('%s: not found' % name)
            if file not in found:
                found.add(file)
                todo.append(file)
    return found


class ProgramHeaders(unittest.TestCase):
    def test_the_lists_are_what_the_programs_include(self):
        lists = named(HERE / 'build_async.py', ('HEADERS', 'LENS_HEADERS'))
        sources = named(HERE / 'build_session.py', ('PROGRAM_SOURCES',), lists)['PROGRAM_SOURCES']
        listed = {(HERE / name).resolve() for name in sources}
        programs = {path for path in listed if path.suffix == '.cu'}
        self.assertEqual(programs, {path.resolve() for path in HERE.glob('async_*.cu')})
        used = set().union(*map(included, programs))
        self.assertEqual(sorted(p.name for p in used - listed), [])
        # (nvrtc_limits.h is <cuda/std/limits> for NanoVDB: gpu_build.rtc_headers.)
        self.assertEqual(sorted(p.name for p in listed - programs - used), ['nvrtc_limits.h'])


if __name__ == '__main__':
    unittest.main()
