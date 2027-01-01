# SPDX-License-Identifier: Apache-2.0
"""Elapsed-time fades for complete XPU snapshots and the existing worker overlays."""
from pathlib import Path
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/python'))
try:
    from PySide2 import QtCore, QtGui, QtWidgets
except ImportError:
    QtWidgets = None


class XpuTiles(unittest.TestCase):
    def test_protocol_checks_tile_boundaries_and_keeps_edge_tiles(self):
        from moonray_modo import buckets
        prefix = '@@MODO_XPU_TILES 7 19 18 '
        line = prefix + '1 32 0,0,8,8 16,16,19,18'
        packet = buckets.parse(line)
        self.assertEqual(buckets.route(line, packet), ('workers', ('xpu_history', 7, 19, 18, [(0,0,8,8), (16,16,19,18)], 1, 32)))
        workers = line.replace('XPU_TILES', 'XPU_WORKERS')
        self.assertEqual(buckets.parse(workers), packet)
        self.assertEqual(buckets.route(workers, packet), ('workers', ('xpu',)+packet))
        for tail in ('0 32', '2 0', '1 64 0,0,9,8', '1 32 4,0,12,8', '1 32 16,16,20,18', '1 32' + ' 0,0,8,8'*513):
            self.assertIsNone(buckets.parse(prefix + tail))

    def test_full_worker_sample_is_immediate_but_linux_waits_for_complete_update(self):
        from moonray_modo.buckets import XpuTileHistory
        tiles = [(8*i,0,8*i+8,8) for i in range(512)]
        windows = XpuTileHistory(occupied=True)
        linux = XpuTileHistory(discrete=True)
        args = (1,4096,8,tiles,1,64,0.)
        self.assertTrue(windows.add(*args))
        self.assertTrue(windows.active())
        self.assertFalse(linux.add(*args))
        self.assertFalse(linux.active())
        self.assertTrue(linux.add(1,4096,8,[],1,64,.01))
        self.assertEqual(dict(linux.outlines(True,.01)), {51:set(tiles)})
        self.assertEqual(len(dict(linux.outlines(False,10.))[51]),64)
        for step,alpha in enumerate((23,15,8),2):
            self.assertTrue(linux.add(1,4096,8,[],step,64,step))
            self.assertEqual(dict(linux.outlines(True,999.)), {alpha:set(tiles)})
        linux.add(1,4096,8,[],5,64,5)
        self.assertFalse(linux.active())

    def test_commit_whole_updates_and_ignore_old_packets(self):
        from moonray_modo.buckets import XpuTileHistory
        history = XpuTileHistory()
        tiles = [(8*i,0,8*i+8,8) for i in range(600)]
        def add(n, rects, now, gen=1):
            return history.add(gen, 4800, 8, rects, n, 64, now)
        def shown(ms, workers=True):
            return {tile:a for a, group in history.outlines(workers, ms/1000.) for tile in group}
        self.assertFalse(add(1, tiles[:512], 0.0))
        self.assertFalse(history.active())
        self.assertTrue(add(1, tiles[512:], .070))
        self.assertFalse(shown(70))
        # Ordered groups follow the complete native report, not packet boundaries.
        self.assertEqual(set(shown(82)), set(tiles[:150]))
        for ms in range(102, 231, 16):
            result = shown(ms)
            coarse = shown(ms, False)
        self.assertEqual(result, dict.fromkeys(tiles, 255))
        self.assertEqual(len(coarse), 75)
        self.assertFalse(add(2, tiles[:512], .231))
        self.assertEqual(history.step, 1)
        self.assertTrue(add(2, [], .232))  # exact multiple of 512
        self.assertFalse(add(1, [tiles[-1]], .240))
        for ms in range(246, 470, 16):
            result = shown(ms)
        self.assertEqual(set(result), set(tiles[:512]))
        self.assertFalse(add(1, tiles[:512], .500, gen=2))
        self.assertFalse(history.active())
        self.assertTrue(add(1, [], .510, gen=2))
        self.assertFalse(shown(510))
        self.assertEqual(set(shown(580)), set(tiles[:512]))

    def test_revisit_and_coarse_aggregation_preserve_current_opacity(self):
        from moonray_modo.buckets import XpuTileHistory
        history = XpuTileHistory()
        a, b = (0,0,8,8), (8,0,16,8)
        history.add(1, 60, 8, [a,b], 1, 64, 0.)
        def visible(workers, ms):
            return {r:alpha for alpha, rects in history.outlines(workers, ms/1000.) for r in rects}
        for ms in range(0, 241, 16):
            before = visible(True, ms)
        self.assertEqual(before[a], before[b])
        history.add(1, 60, 8, [a], 2, 64, .240)
        self.assertEqual(visible(True, 240), before)
        after = visible(True, 256)
        self.assertGreater(after[a], before[a])
        self.assertLess(after[b], before[b])
        for ms in range(256, 601, 16):
            workers = visible(True, ms)
            coarse = visible(False, ms)
        self.assertFalse(workers)
        self.assertEqual(set(coarse), {(0,0,60,8)})
        history.expire(.700, visible=False)
        self.assertFalse(history.active())

    def test_rate_limit_tracks_actual_paints_even_after_stalls(self):
        from moonray_modo.buckets import XpuTileHistory
        tiles = [(x,0,x+8,8) for x in range(0,1600,8)]
        for workers in (True, False):
            history = XpuTileHistory()
            previous, peak = {}, 0
            for step, ms in enumerate((0,33,67,100,134,168,201,235,268,1100,1134,1168,1202,1236,1270,1304,1338),1):
                if ms < 235:
                    history.add(1,1600,8,tiles,step,64,ms/1000.)
                history.expire(ms/1000., workers)
                current = {r:a for a,rs in history.outlines(workers, ms/1000.) for r in rs}
                for rect in current.keys() | previous.keys():
                    # A sixth of the smoothstep ramp spans at most 64 of 255 alpha levels.
                    self.assertLessEqual(abs(current.get(rect,0)-previous.get(rect,0)),64)
                peak = max(peak, max(current.values(),default=0))
                previous = current
            self.assertEqual(peak,255)
            self.assertFalse(previous)


@unittest.skipIf(QtWidgets is None, 'Needs Modo-compatible PySide2')
class BucketIndicators(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def setUp(self):
        from moonray_modo.viewer import SoftwarePreview
        self.view = SoftwarePreview()
        self.view.resize(320, 240)
        self.ms = 0
        self.view._fade_clock = SimpleNamespace(elapsed=lambda: self.ms)
        self.tile = (1, 320, 240, [(0, 0, 64, 64)])
        self.work = (1, 320, 240, [(8, 8, 16, 16), (24, 8, 32, 16)])

    def tearDown(self):
        self.view.close()
        self.view.deleteLater()

    def opacity(self, ms, x=8):
        self.ms = ms
        image = QtGui.QImage(320, 240, QtGui.QImage.Format_ARGB32)
        image.fill(QtCore.Qt.transparent)
        painter = QtGui.QPainter(image)
        try:
            self.view._paint_outlines(painter)
        finally:
            painter.end()
        return image.pixelColor(x, 228).alpha()

    def test_linux_steps_only_on_new_images_and_windows_resets_the_clock(self):
        v = self.view
        v.set_workers(('xpu_history',)+self.work+(1,64))
        self.assertEqual(self.opacity(0),51)
        self.assertEqual(self.opacity(900),51)
        self.assertFalse(v._fade_timer.isActive())
        for step,level in enumerate((23,15,8,0),2):
            v.set_workers(('xpu_history',1,320,240,[],step,64))
            self.assertEqual(self.opacity(900),level)
        v.set_workers(('xpu_history',)+self.work+(6,64))
        self.assertEqual(self.opacity(900),51)
        v.set_workers(('xpu',)+self.work+(1,64))
        self.assertEqual(self.opacity(900),0)
        self.assertTrue(v._fade_timer.isActive())
        self.assertFalse(v.bucket_timeout.isActive())

    def test_xpu_elapsed_fade_and_blue_shared_border(self):
        v = self.view
        v.set_workers(('xpu',)+self.work+(1,64))
        self.assertTrue(v._fade_timer.isActive())
        ramp = [self.opacity(t) for t in range(0, 129, 16)]
        self.assertTrue(all(a < b for a,b in zip(ramp,ramp[1:])), ramp)
        self.assertEqual(ramp[-1], 255)
        # A burst of reports at a fixed time cannot advance the fade.
        for step in range(2, 12):
            v.set_workers(('xpu',1,320,240,[],step,64))
        self.assertEqual(self.opacity(128), 255)
        image = QtGui.QImage(320,240,QtGui.QImage.Format_ARGB32)
        image.fill(QtGui.QColor(50,50,50))
        painter = QtGui.QPainter(image)
        try:
            v._paint_outlines(painter)
        finally:
            painter.end()
        pixel = image.pixelColor(8,228)
        self.assertEqual(pixel, image.pixelColor(16,228))
        self.assertEqual(pixel.getRgb(), (169,205,242,255))
        self.assertEqual(image.pixelColor(15,228).blue(), 50)
        self.assertEqual(image.pixelColor(10,228).red(), 50)
        # Workers stay for 120 ms, then fade over 450 ms.
        for t in range(135,346,15):
            opacity = self.opacity(t)
        self.assertIn(opacity, (127, 128))
        for t in range(360,571,15):
            opacity = self.opacity(t)
        self.assertEqual(opacity, 0)
        v.set_worker_overlay(False)
        # The containing bucket is held for 700 ms and has the same fade.
        self.assertGreater(self.opacity(570, 0), 0)
        for t in range(585,1171,15):
            self.opacity(t, 0)
        self.assertEqual(self.opacity(1171, 0), 0)
        v._fade_step()
        self.assertFalse(v._fade_timer.isActive())
        v.set_worker_overlay(True)
        self.assertEqual(self.opacity(1200), 0)

    def test_windows_grouped_bucket_reaches_full_opacity_and_fades(self):
        self.view.set_worker_overlay(False)
        self.view.set_workers(('xpu',)+self.work+(1,64))
        for ms in range(0, 129, 16):
            self.opacity(ms, 0)
        self.assertEqual(self.opacity(128, 0), 255)
        self.assertEqual(self.opacity(128, 8), 0)  # Worker edges are hidden.
        self.assertEqual(self.opacity(700, 0), 255)
        for ms in range(715, 926, 15):
            alpha = self.opacity(ms, 0)
        self.assertIn(alpha, (127, 128))
        for ms in range(940, 1151, 15):
            alpha = self.opacity(ms, 0)
        self.assertEqual(alpha, 0)

    def test_xpu_shared_grid_is_one_device_pixel_with_unpainted_interiors(self):
        v = self.view
        v.setMinimumSize(0, 0)
        v.resize(64, 64)
        tiles = [(x,y,x+8,y+8) for x in (24,32) for y in (24,32)]
        v.set_workers(('xpu',1,64,64,tiles,1,32))
        for ms in range(0,129,16):
            self.opacity(ms)
        for zoom, dpr in ((1,1), (1.625,1), (2,1), (1,1.5), (1,2), (2,2)):
            v.zoom = zoom
            size = int(64*dpr)
            img = QtGui.QImage(size, size, QtGui.QImage.Format_ARGB32_Premultiplied)
            img.setDevicePixelRatio(dpr)
            img.fill(QtCore.Qt.transparent)
            painter = QtGui.QPainter(img)
            try:
                v._paint_outlines(painter)
            finally:
                painter.end()
            edges = [round((32+i*zoom)*dpr) for i in (-8,0,8)]
            lo,mid,hi = edges
            actual = [(x,y) for y in range(size) for x in range(size) if img.pixelColor(x,y).alpha()]
            expected = [(x,y) for y in range(lo,hi+1) for x in range(lo,hi+1) if x in edges or y in edges]
            self.assertEqual(actual, expected, (zoom, dpr))
            self.assertEqual(img.pixelColor(mid,mid).alpha(), 255)

    def test_xpu_adjacent_edges_do_not_stack_when_zoomed_out(self):
        v = self.view
        v.setMinimumSize(0,0)
        tiles = [(x,y,x+8,y+8) for x in range(0,128,8) for y in range(0,128,8)]
        for size in (16,42,93,128,160):
            v.resize(size,size)
            self.ms = 0
            v.set_workers(('xpu',size,128,128,tiles,1,32))
            previous = bytes(size*size)
            peak = 0
            for self.ms in range(0, 720, 33):
                image = QtGui.QImage(size,size,QtGui.QImage.Format_ARGB32_Premultiplied)
                image.fill(QtCore.Qt.transparent)
                painter = QtGui.QPainter(image)
                try:
                    v._paint_outlines(painter)
                finally:
                    painter.end()
                pixels = bytes(image.constBits())[3::4]
                peak = max(peak,max(pixels))
                self.assertLessEqual(max(abs(a-b) for a,b in zip(previous,pixels)),64)
                previous = pixels
            self.assertGreater(peak, 200)
            self.assertFalse(any(previous))

    def test_gl_edges_at_fractional_zoom(self):
        if self.app.platformName() != 'windows':
            self.skipTest('Requires the Windows Qt OpenGL platform')
        from moonray_modo.viewer import Preview
        class HiddenPreview(Preview):
            def paintGL(self):
                painter = QtGui.QPainter(self)
                try:
                    painter.fillRect(self.rect(), QtCore.Qt.black)
                    self._paint_outlines(painter)
                finally:
                    painter.end()
        v = HiddenPreview()
        try:
            v.setAttribute(QtCore.Qt.WA_DontShowOnScreen, True)
            v.setMinimumSize(0, 0)
            v.resize(42, 42)
            v._fade_clock = self.view._fade_clock
            tiles = [(x,y,x+8,y+8) for y in range(0,128,8) for x in range(0,128,8)]
            v.set_workers(('xpu',1,128,128,tiles,1,32))
            peak = 0
            previous = None
            for self.ms in range(0, 720, 33):
                img = v.grabFramebuffer().convertToFormat(QtGui.QImage.Format_ARGB32_Premultiplied)
                if img.isNull():
                    self.skipTest('No OpenGL framebuffer available')
                blue = bytes(img.constBits())[0::4]
                peak = max(peak, max(blue))
                if previous:
                    self.assertLessEqual(max(abs(a-b) for a,b in zip(previous, blue)), 61)
                previous = blue
            self.assertTrue(190 < peak <= 242)
            self.assertFalse(v.isVisible())
        finally:
            v.close()
            v.deleteLater()

    def test_xpu_revisit_generation_and_switching_engines(self):
        v = self.view
        v.set_workers(('xpu',)+self.work+(1,64))
        for t in range(0,241,16):
            previous = self.opacity(t)
        v.set_workers(('xpu',)+self.work+(2,64))
        self.assertEqual(self.opacity(240), previous)
        self.assertGreater(self.opacity(256), previous)
        v.set_workers(('xpu',2,320,240,[(24,8,32,16)],1,64))
        self.assertEqual(self.opacity(304), 0)
        self.assertGreater(self.opacity(304,24), 0)
        v.set_show_buckets(False)
        self.assertFalse(v._fade_timer.isActive())
        self.assertIsNone(v._xpu_tiles)
        v.set_show_buckets(True)
        v.set_workers(('xpu',)+self.work+(1,64))
        v.set_buckets(None)
        self.assertFalse(v._fade_timer.isActive())
        self.assertIsNone(v._xpu_tiles)
        v.set_buckets(self.tile)
        v.set_workers(('gpu',)+self.work)
        self.assertEqual(v.gpu_workers, self.work)
        self.assertTrue(any(key[3]=='gpu' for key in v._fading))

    def test_real_worker_positions_and_eased_revisit(self):
        v = self.view
        v.set_buckets(self.tile)
        v.set_workers(self.work)
        self.assertEqual({k[2] for k in v._fading}, set(self.work[-1]))
        self.assertLessEqual(v._fade_timer.interval(), 17)
        self.assertEqual(v._fade_timer.timerType(), QtCore.Qt.PreciseTimer)
        ramp = [self.opacity(t) for t in (0, 16, 32, 48)]
        self.assertTrue(all(a < b for a,b in zip(ramp,ramp[1:])), ramp)
        self.assertEqual(self.opacity(48, 24), 255)
        self.assertEqual(self.opacity(48, 20), 0)  # no invented position in the gap
        self.assertEqual(self.opacity(48, 0), 0)   # no coarse grid over the workers
        half = self.opacity(165)
        self.assertTrue(115 < half < 140, half)
        v.set_workers(self.work)
        self.assertEqual(self.opacity(165), half)
        self.assertGreater(self.opacity(181), half)
        self.ms = 500
        v._fade_step()
        self.assertFalse(v._fading)
        self.assertFalse(v._fade_timer.isActive())

    def test_coarse_toggle_and_generation_change(self):
        v = self.view
        v.set_buckets(self.tile)
        v.set_workers(self.work)
        v.set_worker_overlay(False)
        self.assertEqual({k[2] for k in v._fading}, set(self.tile[-1]))
        v.set_worker_overlay(True)
        self.assertEqual({k[2] for k in v._fading}, set(self.work[-1]))
        v.set_buckets(None)
        v.set_workers((2, 320, 240, [(40, 16, 48, 24)]))
        self.assertEqual({k[2] for k in v._fading}, {(40, 16, 48, 24)})
        v.set_show_buckets(False)
        v.set_workers(self.work)
        self.assertFalse(v._fading)

    def test_report_pair_skips_status_rescan_and_routes_once(self):
        from moonray_modo.render import Renderer
        calls = []
        reports = []
        state = SimpleNamespace(bucket_partial='', closed=False, canceled=False, phase='render',
                                session_serial=1, using_session=True, _logged=calls.append,
                                buckets=SimpleNamespace(emit=reports.append), workers=SimpleNamespace(emit=reports.append))
        msg = '\n@@MODO_TILES 1 320 240 0,0,64,64\n@@MODO_WORKERS 1 320 240 8,8,16,16 24,8,32,16\n'
        Renderer._consume_log(state, msg)
        self.assertEqual(reports, [self.tile, self.work])
        Renderer._consume_log(state, msg.replace(' 1 ', ' 2 '))
        self.assertEqual(reports, [self.tile, self.work])
        self.assertFalse(calls)
        state.phase = 'done'
        Renderer._consume_log(state, 'a real message\n'+msg)
        self.assertIn('a real message', ''.join(calls))
        state.phase = 'render'
        state.progress_state = None
        state.backend_log = ''
        state.pool_warnings = 0
        state.backend_status = ''
        Renderer._consume_log(state, msg[:12])
        Renderer._consume_log(state, msg[12:])
        self.assertEqual(reports[2:], [self.tile, self.work])
        self.assertEqual(''.join(calls[-2:]), msg)

    def test_a_drags_own_lines_are_logged_and_looked_through_no_further(self):
        from moonray_modo import render
        calls, looked = [], []
        state = SimpleNamespace(bucket_partial='', closed=False, canceled=False, phase='render', session_serial=1, using_session=True, _logged=calls.append,
                                session=SimpleNamespace(), backend_log='', progress_state=SimpleNamespace(feed=looked.append), pool_warnings=0, backend_status='')
        told = '@@MODO_SESSION TAKEN 7 12.5\n@@MODO_SESSION STEP 7 30.2 0.1\n@@MODO_LIVE 7 3 456 456\n'
        with mock.patch.object(render.native, 'execution_status', lambda text: looked.append('status')):
            render.Renderer._consume_log(state, told)
            self.assertEqual((calls, looked, state.backend_log), ([told], [], told))
            # (One of another kind among them, or half of one: all of it is.)
            render.Renderer._consume_log(state, told + 'MoonRay XPU2: finished in 2.0 s\n')
            self.assertEqual(len(looked), 2)
            render.Renderer._consume_log(state, told + '@@MODO_SESS')
            self.assertEqual(len(looked), 4)


if __name__ == '__main__':
    unittest.main()
