# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""XPU2 renders a scene with no geometry itself, on the processor and the graphics card, and takes Light and Material
Samples up to 16 (2026-12-07), read from its source. The scene's preparation let an empty scene through on the
processor (cpu_scene.h); on the card, building a tree over no instances failed with OptiX error 7001 and the scene went
to MoonRay XPU all the same, until the empty tree was left out (async_gpu.h): a ray traced against the empty handle
misses. Checked by the validation kit against MoonRay XPU (an environment alone; a mesh at 16 x 16)."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
XPU2 = ROOT / 'xpu2/interactive'


class EmptyScene(unittest.TestCase):
    def test_the_plan_lets_it_through(self):
        source = (XPU2 / 'cpu_scene.h').read_text(encoding='utf-8')
        self.assertIn('need(paths?true:(!allGeometry.empty()&&allGeometry==setGeometry),"Geometry sets must contain exactly the rendered meshes");', source)

    def test_the_card_builds_no_tree_over_nothing(self):
        source = (XPU2 / 'async_gpu.h').read_text(encoding='utf-8')
        body = source[source.index('void buildTops(const cpu::Plan& plan) {'):]
        body = body[:body.index('auto instanceBuffer')]
        self.assertIn('if (instances_.empty()) {', body)
        self.assertIn('scene_.traversable = 0;', body)
        self.assertIn('return;', body)


class SmallInstances(unittest.TestCase):
    def test_a_very_small_instance_is_not_singular(self):
        # A replicator's jellies scaled to a ten-thousandth (determinant under 1e-12) refused the whole scene
        # ("Singular instance transform", 2026-12-08); only a determinant of exactly 0 has no inverse.
        source = (XPU2 / 'cpu_scene.h').read_text(encoding='utf-8')
        body = source[source.index('inline void placeInstance(Mesh& e,const rdl::Mat4d& given){'):]
        body = body[:body.index('const auto w=x.inverse();')]
        self.assertIn('const bool singular=!(std::abs(det)>0.0);', body)
        self.assertNotIn('1e-12', body.split('const bool singular')[1])

    def test_an_instance_not_a_number_is_left_out_not_the_scene(self):
        # A replicator's texture giving a transform that is not a number on some entry: that instance is placed as
        # nothing (scaled to zero), where XPU2 refused the whole scene ("Singular instance transform", 2026-12-11).
        source = (XPU2 / 'cpu_scene.h').read_text(encoding='utf-8')
        self.assertNotIn('need(std::isfinite(det),"Singular instance transform")', source)
        body = source[source.index('inline void placeInstance(Mesh& e,const rdl::Mat4d& given){'):]
        body = body[:body.index('const auto w=x.inverse();')]
        self.assertIn('finite=finite&&std::isfinite(given[r][c]);', body)
        self.assertIn('const rdl::Mat4d x=finite?given:rdl::Mat4d(0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,1);', body)
        self.assertIn('if(!std::isfinite(det))det=0.0;', body)


class LargeUploads(unittest.TestCase):
    def test_large_uploads_go_through_two_buffers_waiting_on_their_own_copies(self):
        # Pinned RAM never holds a large array whole; two 64 MB buffers in turn, each waited for by its own event on the
        # upload stream, never the whole card (the user, 2026-12-11: no hitch in a live preview's edits).
        gpu = (XPU2 / 'async_gpu.h').read_text(encoding='utf-8')
        self.assertIn('if (bytes > StagingChunk) return uploadLarge(data, bytes);', gpu)
        self.assertIn('static constexpr size_t StagingChunk = size_t(64) << 20;', gpu)
        self.assertIn('B uploadStaging_[2];', gpu)
        self.assertIn('if (uploadPending_[k]) landed(*uploadLanded_[k]);', gpu)
        self.assertIn('driver.cuEventRecord_p(uploadLanded_[k]->value, stream_)', gpu)
        body = gpu[gpu.index('B uploadLarge('):gpu.index('// An acceleration structure, compacted')]
        self.assertNotIn('cuCtxSynchronize', body)


class WhatRanOut(unittest.TestCase):
    def test_textures_shrink_only_when_they_are_the_cause(self):
        # The user's Hyundai (2026-12-11): rounded edges' data filled XPU2's pinned RAM, and XPU2 shrank its textures four
        # times over before leaving the scene to MoonRay XPU. A budget run out is the textures' doing only where texture
        # memory is asked for or textures hold a quarter of it; else it is said as what ran out and what asked for it
        # ("yes" to that, 2026-12-11).
        lane = (XPU2 / 'gpu_lane.h').read_text(encoding='utf-8')
        self.assertIn('const bool theirs=texture||textures*4>=used;', lane)
        self.assertIn('" MB asked for "+(allocating?allocating:"the scene")', lane)
        self.assertIn('(theirs?" (textures the cause)":"")', lane)
        self.assertIn('used+=n;if(texture)textures+=n;', lane)
        self.assertIn('if(texture)(pinned?d.texturePinned:d.textureDevice)-=bytes;', lane)
        self.assertIn('Allocating texturesWhat("the textures\' pixels");', lane)
        session = (XPU2 / 'xpu2_session.cc').read_text(encoding='utf-8')
        self.assertIn('why.find("textures the cause") != std::string::npos', session)
        gpu = (XPU2 / 'async_gpu.h').read_text(encoding='utf-8')
        # Every texture allocation of the asynchronous lane named as one (textureMemory: its name says "texture").
        for label in ("a texture's coarser levels", 'texture tiles on their way to the card', 'the fine-detail texture cache'):
            self.assertIn('Allocating what("%s")' % label, gpu)


class CoarseRenders(unittest.TestCase):
    def test_renders_start_coarse_without_restarting(self):
        # 2026-12-11: the coarse pass restarted the mosquito at 83%, so renders waited for the full scene. 2026-12-13 (the
        # user: "first pixel timing and accumulative updates without restart"; "you should have it viewable even for
        # animation"): renders take the coarse first pass again, the full frame's pictures going on from its own (carryOn),
        # its switch still gone ("remove the coarse first picture option").
        session = (XPU2 / 'xpu2_session.cc').read_text(encoding='utf-8')
        self.assertIn('limits.coarse = coarseFirst && !plan && heavyTessellation();', session)
        self.assertIn('carryOn(reached);', session)
        self.assertNotIn('XPU2_SESSION_COARSE_RENDERS', session)
        # The coarse pass on the card alone, its launches cut short once the full geometry is ready (11.8 s to finish
        # them on a heavy dragon), and a subdivision surface's stand-in its control cage, not MoonRay's subdivision.
        self.assertIn('if (firstOptions.mode == 2) firstOptions.mode = 1;', session)
        self.assertIn('firstOptions.cutShortOnCancel = true;', session)
        render = (XPU2 / 'async_render.h').read_text(encoding='utf-8')
        self.assertIn('if (cancelled && failure.empty() && useGpu && (o.abandonOnCancel ? o.cutOnAbandon : o.cutShortOnCancel || o.cutOnCancel)) {', render)
        # One launch out, not two, where a stop cuts it short; and in Rhea's passes in order (2026-12-23), a new drag
        # waiting for the one that is out.
        self.assertIn('gpu_->ready() && !((o.cutShortOnCancel || (full && state.inOrder())) && gpu_->inFlight())', render)
        gpu = (XPU2 / 'async_gpu.h').read_text(encoding='utf-8')
        self.assertIn('void cutShort() {', gpu)
        self.assertIn('driver.cuEventQuery_p(cutDone_->value);', gpu)
        # Nor are the samples in hand waited for, as many as the card has threads (2026-12-30: up to half a second through a lens and
        # glass): each path ends at the next surface it comes to, as one whose texture is not there yet, which reaches no film.
        material = (XPU2 / 'async_material.cu').read_text(encoding='utf-8')
        self.assertIn('return params.mode == 0 && *const_cast<const volatile U32*>(&params.state->claimed[params.slot]) >= 0x80000000u;', material)
        self.assertLess(material.index('if (cutShort()) return tex::Miss;'), material.index('return shade::shadeMaterial('))
        # (And a shadow ray's way through glass and leaves, where a sample may spend most of its time.)
        self.assertIn('if (cutShort()) return tex::Miss;\n    return shade::materialPresence(', material)
        self.assertIn('*static_cast<U32*>(cutPast_->host()) = 0x80000000u;', gpu)
        self.assertIn('parkedTail_ = cut_ ? parkedIssued_ : state.parkedTail;', gpu)
        self.assertIn('parkedTail_ = parkedIssued_ = 0;\n        cut_ = false;', gpu)
        scene = (XPU2 / 'cpu_scene.h').read_text(encoding='utf-8')
        self.assertIn('const bool cage=cageOn&&coarseTessellation()&&paths&&subdGeometry', scene)
        self.assertIn('if(cage){displacementShader=nullptr;objectDisplaced=false;}', scene)
        self.assertIn('if(paths&&get<rdl::Bool>(o,"is_subd")&&!cage){', scene)
        kit = ROOT / 'kit/MoonRayForModo'
        for name in ('python/moonray_modo/preferences.py', 'python/moonray_modo/native.py', 'preferences.cfg', 'lxserv/moonray_preferences.py'):
            text = (kit / name).read_text(encoding='utf-8')
            self.assertNotIn('coarse_renders', text, name)
            self.assertNotIn('CoarseRenders', text, name)


class ManyTextures(unittest.TestCase):
    def test_past_256_textures(self):
        # The user's attic scene went over to MoonRay XPU at "At most 256 textures" (2026-12-11). The limit is a sanity
        # one now; xpu2/interactive/many_textures_test.py renders 300 textures on each lane (0.6.3's XPU2 refuses it).
        source = (XPU2 / 'map_admission.h').read_text(encoding='utf-8')
        self.assertNotIn('table.size() < 256', source)
        self.assertIn('need(table.size() < 65536, "At most 65536 textures");', source)
        self.assertIn("p.add_argument('--count', type=int, default=300)", (XPU2 / 'many_textures_test.py').read_text(encoding='utf-8'))


class Samples(unittest.TestCase):
    def test_up_to_16(self):
        scene = (XPU2 / 'cpu_scene.h').read_text(encoding='utf-8')
        self.assertIn('bsdfSamples>=1&&bsdfSamples<=16&&lightSamples>=1&&lightSamples<=16', scene)
        integrator = (XPU2 / 'async_integrator.h').read_text(encoding='utf-8')
        self.assertIn('c.bsdfSamples > 256 || c.lightSamples == 0 || c.lightSamples > 256', integrator)
        # Past 8 x 8 a light's draws start a branch of their own every 64.
        self.assertIn('lid.branch = childBranch(lightAddress, s >> 6, 1);', integrator)


if __name__ == '__main__':
    unittest.main()
