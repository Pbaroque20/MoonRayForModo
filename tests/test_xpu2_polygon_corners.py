# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""XPU2 gives a WireframeMap (and the wireframe output) each triangle's polygon corners on the CPU and the GPU alike, and
keeps or caches a mesh only with the corners its materials want. The processing soak's Wireframe cells (2026-12-02)
showed every quad's diagonal: first where a mesh came from the geometry cache (354b1c40), then in each tile the GPU
rendered (async_gpu.h uploaded no corners). Source checks; no GPU."""
import unittest
from pathlib import Path

XPU2 = Path(__file__).resolve().parents[1] / 'xpu2/interactive'


class PolygonCorners(unittest.TestCase):
    def test_gpu_uploads_the_corners_and_the_vertices_they_index(self):
        gpu = (XPU2 / 'async_gpu.h').read_text(encoding='utf-8')
        self.assertIn('if (!m.polyVertices.empty()) {', gpu)
        self.assertIn('attributes.polyVertices = reinterpret_cast<const U32*>(poly->pointer);', gpu)
        self.assertIn('attributes.positions = reinterpret_cast<const surface::V3*>(vertices->pointer);', gpu)

    def test_cpu_gives_them_too(self):
        cpu = (XPU2 / 'async_cpu.h').read_text(encoding='utf-8')
        self.assertIn('attributes.polyVertices = data.polyVertices.empty() ? nullptr : data.polyVertices.data();', cpu)

    def test_kept_and_cached_meshes_match_the_corners_wanted(self):
        scene = (XPU2 / 'cpu_scene.h').read_text(encoding='utf-8')
        self.assertIn('const std::string sharedKey=o.getName()+piece.suffix+(polysWanted&&paths?"|polyvertices":"");', scene)
        self.assertEqual(scene.count('old.data->polyVertices.empty()==!(polysWanted&&paths)'), 2)
        self.assertEqual(scene.count('(polysWanted?"|polyvertices":"")'), 2)


if __name__ == '__main__':
    unittest.main()
