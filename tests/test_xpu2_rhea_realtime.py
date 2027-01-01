# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""XPU2 RT (Rhea): Rhea as XPU2's realtime engine by default (Preferences: XPU2 RT engine), XPU2 RT following a drag of
the viewport's camera when chosen (XPU2 RT follows drags, off by default), Rhea's outputs written only into realtime
scenes XPU2 renders with Rhea, the session told the engine, and the status saying "XPU2 Rhea active" while Rhea renders
realtime."""
import sys
import types
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/python'))
ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'kit/MoonRayForModo/python/moonray_modo'

try:
    from moonray_modo import preferences
except ImportError:
    # Without Qt: only what the module names when it is read, taken away at once (as test_moonlightipr_follow_drags).
    qt = types.ModuleType('PySide2')
    qt.QtCore = types.SimpleNamespace(QSettings=None)
    qt.QtWidgets = types.SimpleNamespace(QDialog=object)
    sys.modules['PySide2'] = qt
    try:
        from moonray_modo import preferences
    finally:
        del sys.modules['PySide2']
        sys.modules.pop('moonray_modo.preferences', None)
        vars(sys.modules['moonray_modo']).pop('preferences', None)

from moonray_modo import native, rdla


class Store(dict):
    def value(self, key, default=None):
        return self.get(key, default)


def read(key, stored=None):
    held = preferences.Preferences.__new__(preferences.Preferences)
    held.store = Store() if stored is None else Store({key: stored})
    return held.get(key)


class Preferences(unittest.TestCase):
    def test_rhea_is_the_default_engine(self):
        self.assertEqual(read('xpu2/rt_engine'), 'rhea')
        self.assertEqual(read('xpu2/rt_engine', 'xpu2'), 'xpu2')

    def test_follow_drags_off_unless_chosen(self):
        self.assertIs(read('xpu2/follow_drags'), False)
        self.assertIs(read('xpu2/follow_drags', 'true'), True)

    def test_in_the_preferences_window(self):
        text = (SOURCE / 'preferences.py').read_text(encoding='utf-8')
        self.assertIn("combo('xpu2/rt_engine', [('Rhea', 'rhea'), ('XPU2', 'xpu2')]", text)
        self.assertIn("check('xpu2/follow_drags', 'XPU2 RT follows drags'", text)

    def test_the_session_is_told_the_engine(self):
        text = (SOURCE / 'native.py').read_text(encoding='utf-8')
        self.assertIn("'XPU2_SESSION_RT_ENGINE': xpu2_rt_engine()", text)


class Outputs(unittest.TestCase):
    def test_rheas_outputs(self):
        lines = '\n'.join(rdla.rhea_lines('C:/tmp/preview.rhea.exr'))
        for name in ('/rhea_emission', '/rhea_direct', '/rhea_albedo', '/rhea_diffuse', '/rhea_depth_min', '/rhea_depth_max'):
            self.assertIn('RenderOutput("%s")' % name, lines)
        self.assertIn('["lpe"] = "C[<L.>O]"', lines)
        self.assertIn('["lpe"] = "C[DGS][<L.>O]"', lines)
        self.assertIn('["material_aov"] = "albedo"', lines)
        self.assertEqual(lines.count('["state_variable"] = 11'), 2)
        self.assertIn('["math_filter"] = 2', lines)
        self.assertIn('["math_filter"] = 3', lines)

    def test_only_realtime_xpu2_with_rhea_takes_them(self):
        text = (SOURCE / 'render.py').read_text(encoding='utf-8')
        self.assertIn("if snapshot['_xpu2'] and snapshot.get('_realtime') and not request['output'] and native.xpu2_rt_engine()=='rhea':", text)
        text = (SOURCE / 'rdla.py').read_text(encoding='utf-8')
        self.assertIn("if scene.get('_rhea_outputs') and not output_file:", text)


class Status(unittest.TestCase):
    def setUp(self):
        self.gpu, self.cpu = native._gpu, native._cpu
        native._gpu, native._cpu = (lambda: 'GPU'), (lambda: 'CPU')

    def tearDown(self):
        native._gpu, native._cpu = self.gpu, self.cpu

    def test_rhea_active_while_rhea_renders_realtime(self):
        log = ('MoonRay XPU2 preview session: CPU and GPU, adaptive passes on the host\n'
               "MoonRay XPU2: realtime by Rhea (persistent probes; XPU2's samples where they do not hold)\n")
        self.assertEqual(native.execution_status(log), 'XPU2 Rhea active (GPU + CPU)')

    def test_xpu2_active_again_when_a_frame_is_xpu2s_alone(self):
        log = ('MoonRay XPU2 preview session: CPU and GPU, adaptive passes on the host\n'
               "MoonRay XPU2: realtime by Rhea (persistent probes; XPU2's samples where they do not hold)\n"
               "MoonRay XPU2: frames by XPU2 alone, not Rhea's: not realtime\n")
        self.assertEqual(native.execution_status(log), 'XPU2 active (GPU + CPU)')

    def test_xpu2_active_without_rhea(self):
        log = 'MoonRay XPU2 preview session: CPU and GPU, adaptive passes on the host\n'
        self.assertEqual(native.execution_status(log), 'XPU2 active (GPU + CPU)')

    def test_rheas_own_line_replaces_xpu2s_status(self):
        # The session's rheaStatus: how much of the view the store knew, and whether XPU2 is teaching it now; the frame's
        # summary line after it ("realtime by Rhea: ...") leaves it.
        log = ('MoonRay XPU2 preview session: CPU and GPU, adaptive passes on the host\n'
               "MoonRay XPU2: realtime by Rhea (persistent probes; XPU2's samples where they do not hold)\n"
               '@@MODO_XPU2 RHEA 81 1\n'
               "MoonRay XPU2: realtime by Rhea: a move (the last picture moved), then XPU2's frame at rest stopped in 0.20 s\n")
        self.assertEqual(native.execution_status(log), 'Rhea · 81% of the view known · learning')
        self.assertEqual(native.execution_status(log + '@@MODO_XPU2 RHEA 97 0\n'), 'Rhea · 97% of the view known')
        # Its fourth word: cold, said instead of a share that counts what no cell holds yet; not cold once both phases are through.
        for cold in ('0 0 1', '90 0 1', '90 1 1'):
            self.assertEqual(native.execution_status(log + '@@MODO_XPU2 RHEA %s\n' % cold), 'Warming light cache')
            # (XPU2's own line about Rhea, printed after it, leaves it)
            self.assertEqual(native.execution_status(log + '@@MODO_XPU2 RHEA %s\nMoonRay XPU2: realtime by Rhea: a move\n' % cold), 'Warming light cache')
        self.assertEqual(native.execution_status(log + '@@MODO_XPU2 RHEA 90 1 1\n@@MODO_XPU2 RHEA 100 0 0\n'), 'Rhea · 100% of the view known')
        self.assertTrue(native.says_rhea('Warming light cache') and native.says_rhea('Rhea · 3% of the view known'))
        self.assertFalse(native.says_rhea('XPU2 active (GPU + CPU)') or native.says_rhea(None))
        # A scene Rhea does not take after it: XPU2's own status again.
        self.assertEqual(native.execution_status(log + "MoonRay XPU2: frames by XPU2 alone, not Rhea's: not realtime\n"),
                         'XPU2 active (GPU + CPU)')


class Drags(unittest.TestCase):
    def test_a_camera_drag_step_is_the_cameras_place_alone(self):
        # rdla.camera_delta: the camera block's node_xform as the whole scene's text writes it, nothing else.
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from test_compatibility_035 import scene
        from moonray_modo import rdla
        s = scene()
        delta = rdla.camera_delta(s)
        self.assertTrue(delta.startswith('PerspectiveCamera("/modo/camera") {\n'))
        self.assertEqual(delta.count('\n'), 3)
        line = [l for l in rdla.scene_text(s, 64, 36, 1, 0, None).splitlines() if '["node_xform"]' in l][0]
        self.assertIn(line.strip(), delta)
        # Sent as it is (absolute), no whole scene written beside it; the step marked so in the kit.
        persistent = (SOURCE / 'persistent.py').read_text(encoding='utf-8')
        self.assertIn("absolute=bool(prepared and prepared.get('absolute') and self.applied)", persistent)
        self.assertIn("alone=absolute or (delta is not None and bool(getattr(self,'xpu2_active',False)))", persistent)
        self.assertIn("full='none' if alone else self._write_scene(", persistent)
        render = (SOURCE / 'render.py').read_text(encoding='utf-8')
        self.assertIn("snapshot.get('_camera_delta') and applied and getattr(self.session,'xpu2_active',False)", render)

    def test_an_xpu2_drags_release_is_a_move_alone(self):
        # Its steps went as moves alone: the release too, the scene not read, hashed or written whole again; unmarked, so
        # XPU2's frame follows. Anything else edited (full, changed settings, a blurred preview) reads it the usual way.
        text = (SOURCE / 'panel.py').read_text(encoding='utf-8')
        self.assertIn("if (fast is None and not held and xdrag and not blurred and not full and not changed and reuse in (True,'transforms') and items", text)
        # Not with an Ocean Plane: its rings are made around the camera only by a reading of the scene.
        self.assertIn("and not ocean_plane and (getattr(self,'_drag_scene',None) is not None or poses)", text)
        self.assertIn("ocean_plane=any(mesh.get('_ocean_plane') for mesh in", text)
        # (Checked by a reading at the next tick only where more than cameras and lights moved: test_release_after_drag.)
        self.assertIn("release_move=True;self._drag_count('released as a move alone')", text)
        self.assertIn("if reuse is not True:moved.update(items)", text)
        self.assertIn("elif release_move:", text)
        release = text.split('elif release_move:', 1)[1].split('elif fast is not None and xdrag:', 1)[0]
        self.assertIn('self._submit(scene,', release)
        self.assertNotIn('_xpu2_drag', release)

    def test_the_live_tick_follows_xpu2_drags(self):
        text = (SOURCE / 'panel.py').read_text(encoding='utf-8')
        self.assertIn('xdrag=not ipr and self._xpu2_drags()', text)
        # (But where the drag's steps are of something else, and all that it reaches is known: the viewport's camera stands.)
        self.assertIn("polled=self._camera_moved() if held and (ipr or xdrag) and not full and 'of things' not in (self.__dict__.get('_known_in_pull') or ()) else set()", text)
        self.assertIn('if others and not carried and all_told(self._drag_reshaped,others) and', text)
        self.assertIn("if not self.preferences.get('xpu2/follow_drags'):return False", text)
        # A step sent as it comes: not held at a first sample as MoonLightIPR's are.
        self.assertIn("elif fast is not None and xdrag:", text)
        # A light's or a MoonRay item's marked a drag's as well: sent as edits, each stopped the one before it, and a light pulled
        # showed nothing until the release.
        steps = text.split('elif fast is not None and xdrag:', 1)[1]
        self.assertIn('step=dict(scene,_xpu2_drag=True)', steps[:steps.index('self._submit(step')])


class Session(unittest.TestCase):
    def test_the_session_runs_rhea_for_realtime(self):
        text = (ROOT / 'xpu2/interactive/xpu2_session.cc').read_text(encoding='utf-8')
        self.assertIn('#include "../../rhea/rhea_realtime.h"', text)
        self.assertIn('else if (rheaNow)', text)
        # An edit forgets Rhea's picture; the camera alone whose plan was made again (geometry tessellated for the camera)
        # keeps it all, the last picture kept to move. So does an edit of materials alone, but for the cells of the objects
        # that wear them (rheaKeeps); of Render Booleans' cuts, but for what they show (rheaCuts); and something made or taken away, but for
        # its own (rheaObjects).
        self.assertIn('if (rheaWanted && fresh && !scene.cameraFrom && !rheaKeeps && !rheaCuts && !rheaObjects && !rheaMoves) {', text)
        self.assertIn('rheaView.store.forget(of, rheaKeptWeight);', text)
        self.assertIn('if (!scene.cameraEdit) {', text)
        # (Its store set aside under the scene's key first: Rhea's radiance cache, rhea/rhea_cache.h, test_rhea_cache.)
        self.assertIn('rheaPutBy();\n                            rheaView.reset();', text)
        self.assertIn('const auto held = rheaCache.park(rheaView.store, stands);', text[text.index('auto rheaPutBy = [&]('):][:300])
        # What it last showed is kept through the reset: a frame with nothing to warp fades XPU2 in over it.
        self.assertIn('rheaView.screenWarp(*scene.plan);', text)
        self.assertIn('MoonRay XPU2: realtime by Rhea (', text)
        self.assertIn("MoonRay XPU2: frames by XPU2 alone, not Rhea's: ", text)

    def test_a_light_or_an_object_pulled(self):
        # Its steps let the store go, each: the card draws them with the object where it is now, nothing is learned of the light as
        # it was, no key is made for a store the next step lets go of, and XPU2 waits until the mouse has rested.
        text = (ROOT / 'xpu2/interactive/xpu2_session.cc').read_text(encoding='utf-8')
        placed = text.index('const auto placedOnCard = [&] {')
        self.assertLess(text.index('drainGpu();\n                    placedOnCard();', placed), text.index('rheaEarlyDone = rheaEarlyPhaseOne(rheaAtOnce);', placed))
        dropped = text.index('if ((scene.placementEdit || rheaCuts || scene.objectEdit || scene.lampsEdit) && !envOn("XPU2_SESSION_RHEA_HARVEST_MOVED", false)) rheaHarvestPlan.reset();')
        self.assertLess(dropped, text.index('if (rheaHarvestPlan && !(rheaHeldStep && rheaHarvestLater && !rheaHarvestBurst)) {'))
        self.assertIn('rheaPassing = rheaDragStep && scene.placementEdit;', text)
        self.assertIn('if (!rheaPassing && rheaCache.on() &&', text)
        self.assertIn('if (rheaPassing || rheaKeyLater) rheaView.storeOptions();', text)
        self.assertIn('rheaPassing = false, rheaKeyLater = true;', text)
        self.assertIn('const bool rheaMoveHeld = (rheaFilling || rheaView.stood || still.on) && (scene.placementEdit || rheaCuts) && rheaMoveWait > 0;', text)
        self.assertIn('if (rheaEarlyDone && rheaDragStep && rheaDragAlone && (!rheaFilling || rheaMoveHeld)) {', text)

    def test_a_materials_value_pulled_lets_the_light_cache_go_once(self):
        # Each step of a colour being dragged is drawn by phase one alone: the store's light, the scene's key and the card's
        # own scene are left to the release, which lets go of every object pulled since the drag began.
        text = (ROOT / 'xpu2/interactive/xpu2_session.cc').read_text(encoding='utf-8')
        self.assertIn('const bool rheaPull = rheaKeeps && rheaDragStep && rheaView.op.light;', text)
        steps = text[text.index('const bool rheaPull = '):]
        pull = steps[steps.index('if (rheaPull) {'):steps.index('} else if (rheaKeeps) {')]
        self.assertIn('rheaView.materialsEdited();', pull)
        self.assertNotIn('rheaLetsGo', pull)
        release = steps[steps.index('} else if (!rheaDragStep && (!fresh || scene.cameraFrom) && !rheaPulled.empty()'):][:500]
        self.assertIn('rheaLetsGo = rheaPulled;', release)
        self.assertIn('for (size_t g = 0; g < rheaPulled.size(); ++g) rheaPulled[g] |= scene.materialsGone[g];', text)
        self.assertIn('if (!gpu || !gpuUsable || gpuPlan == scene.plan || pulled) {', text)

    def test_a_materials_edit_is_shown_at_once(self):
        # Its first picture waited for the light cache to be gone through, came in three rings and faded in over 0.4 s: the
        # new look stood 0.9 s after the edit. Drawn in one go, the cache gone through after it, shown as it is.
        text = (ROOT / 'xpu2/interactive/xpu2_session.cc').read_text(encoding='utf-8')
        fade = text[text.index('const double rheaEditFade = [] {'):][:260]
        self.assertIn('return v ? std::clamp(std::atof(v), 0.0, 10.0) : 0.0;', fade)
        self.assertIn('const double seconds = rheaKeeps || rheaCuts || rheaObjects || rheaMoves || scene.lampsEdit ? rheaEditFade : rheaCacheFade; fresh && rheaWanted && seconds > 0', text)
        self.assertIn('const bool ringsShown = !(rheaDragStep || atOnce) || ', text)
        # And a drag's release (its rings, over the coarse picture, blurred what lies beside the middle for a moment).
        self.assertIn('const bool rheaAtOnce = rheaKeeps || rheaCuts || rheaObjects || rheaMoves || scene.lampsEdit || (rheaWasDragging && !rheaDragStep);', text)
        self.assertLess(text.index('const bool rheaAtOnce = '), text.index('rheaWasDragging = rheaDragStep;'))
        self.assertIn('const bool ringsShown = !(rheaDragStep || rheaAtOnce) || ', text)
        self.assertIn('rheaEarlyDone = rheaEarlyPhaseOne(rheaAtOnce);', text)
        drawn = text.index('rheaEarlyDone = rheaEarlyPhaseOne(rheaAtOnce);')
        self.assertLess(drawn, text.index('if (!rheaLetsGo.empty()) rheaLetGo(rheaLetsGo);'))
        # But where the cache holds the old look itself (skin's colour as seen): gone before the picture.
        self.assertLess(text.index('if (rheaOldLook) rheaLetGo(rheaPulled);'), drawn)
        store = (ROOT / 'rhea/object_warp.h').read_text(encoding='utf-8')
        shows = store[store.index('bool showsColourOf('):][:400]
        self.assertIn('if (!op.lightOnly) return true;', shows)
        self.assertIn('facings.count(std::uint32_t(k) | SeenAs)', shows)

    def test_the_card_shades_an_edits_first_pictures_with_the_edited_materials(self):
        # Phase one after a material's edit runs before the card's scene is made again: its points were shaded with the
        # materials of the scene before, so a textured material showed its old look until XPU2's own pictures came.
        text = (ROOT / 'xpu2/interactive/xpu2_session.cc').read_text(encoding='utf-8')
        self.assertIn('envOn("XPU2_SESSION_RHEA_LIGHT_CARD", true) && gpu->rheaMaterials(scene.plan))', text)
        lane = (ROOT / 'xpu2/interactive/async_gpu.h').read_text(encoding='utf-8')
        launch = lane[lane.index('if (RheaMatter& q = rheaMatter_; q.on) {'):][:1400]
        for given in ('p.materialPool = ', 'p.meshMaterials = ', 'p.materials = '):
            self.assertIn(given, launch)
        # Off again wherever the card's scene is made or takes the materials itself.
        for made in ('        scene_ = {};\n        rheaMatter_.on = false;', '        rheaMatter_.on = false;\n        scene_.materials = '):
            self.assertIn(made, lane)
        # (sendMaterials: an edit of materials alone, one of Render Booleans' cuts, and something made or taken away.)
        self.assertEqual(lane.count('        sendMaterials(*plan, '), 3)

    def test_an_edit_of_materials_alone_keeps_the_cards_scene(self):
        # Made whole again it began without one texture tile read, and each edit read them all anew.
        lane = (ROOT / 'xpu2/interactive/async_gpu.h').read_text(encoding='utf-8')
        fits = lane[lane.index('const char* materialsMisfit(const cpu::Plan& plan, bool others = false) const {'):][:900]
        for asked in ('plan.textures != plan_->textures', 'plan.dwaSlots > plan_->dwaSlots', 'plan.mapRegisters > plan_->mapRegisters',
                      'plan.glitter != plan_->glitter', '!sameBytes(plan.materialPool, plan_->materialPool, plan_->materialPool.size())'):
            self.assertIn(asked, fits)
        text = (ROOT / 'xpu2/interactive/xpu2_session.cc').read_text(encoding='utf-8')
        kept = text[text.index('const auto materialsSent = [&] {'):][:1100]
        for asked in ('!gpuButLook ? ', '!async::GpuLane::cpuOnly(scene.plan).empty() ? ', 'Scene::sameButFiles(*gpuPlan->aovs, *scene.plan->aovs, true)',
                      ': gpu->updateMaterials(scene.plan);'):
            self.assertIn(asked, kept)

    def test_another_picture_size_goes_with_the_camera(self):
        # The kit's Fit to window with RT on (the user, 2026-12-27): another size of the picture loaded the scene whole.
        session, scene, lane = ((ROOT / 'xpu2/interactive' / name).read_text(encoding='utf-8') for name in ('xpu2_session.cc', 'cpu_scene.h', 'async_gpu.h'))

        def body(text, name):
            begun = text.index(name)
            return text[begun:text.index('\n    }\n' if text is not scene else '\n}\n', begun)]
        self.assertIn('(*a)->getName() != "image_width" && (*a)->getName() != "image_height"', body(session, 'bool sizeAlone('))
        for edits in ('bool onlyPlacementsDirty(', 'bool onlyCameraDirty(', 'bool onlyMaterialsDirty('):
            self.assertIn('sizeAlone(', body(session, edits), edits)
        camera = body(scene, 'inline bool updateCamera(')
        self.assertLess(camera.index('takeSize(plan,sv)'), camera.index('admitCamera('))
        self.assertIn('plan.frustumViewports.clear();', camera, 'the last camera\'s windows go')
        # What the picture is kept in is of the plan's size, whichever way the plan came to the card.
        for way in ('void updateCamera(', 'bool updatePlacements(', 'const char* updateMaterials('):
            held = body(lane, way)
            self.assertLess(held.index('const bool resized = otherSize(*plan);'), held.index('plan_ = plan;'), way)
            self.assertIn('if (resized) resizeFilms(*plan);', held, way)
        # And so is what the display filters read the size from.
        self.assertIn('prepare(canonical->replica(), *plan->aovs, dso.string(), plan->width, plan->height, &source->getSceneVariables())', session)
        self.assertEqual(session.count('keepDisplayFilters(sized);'), 2, 'after a camera alone, and after what was moved')
        self.assertIn('if (sized || plan->aovs != displayFiltersOf) prepareDisplayFilters();', body(session, 'void keepDisplayFilters('))

    def test_display_filters_are_the_same_whichever_copy_of_the_scene_they_are_of(self):
        # An outputs' plan names a scene's filters: the replica's after a whole preparation, the scene's own where it was planned
        # again for the pictures' new files. Compared as addresses, a film over the picture had every step of a camera prepare the
        # scene whole.
        session = (ROOT / 'xpu2/interactive/xpu2_session.cc').read_text(encoding='utf-8')
        files = session[session.index('static bool sameButFiles('):]
        files = files[:files.index('\n    }\n')]
        self.assertIn('!sameFilters(a.displayFilters, b.displayFilters)', files)
        self.assertNotIn('a.displayFilters != b.displayFilters', session)
        same = session[session.index('static bool sameFilters('):]
        same = same[:same.index('\n    }\n')]
        self.assertIn('x->getName() == y->getName() && x->getSceneClass().getName() == y->getSceneClass().getName()', same)
        # The filters made ready point into the plan they were made for, which stays for as long as they do.
        made = session[session.index('void prepareDisplayFilters() {'):]
        self.assertIn('displayFiltersOf = plan->aovs;', made[:made.index('\n    }\n')])

    def test_every_second_sample_is_kept_wherever_the_noise_is_asked_for(self):
        # The kit works a picture's noise out from the two halves of its samples (render_noise). The card kept the second of
        # them in a frame by generations alone, and a stopped picture had none.
        frame = (ROOT / 'xpu2/interactive/async_render.h').read_text(encoding='utf-8')
        self.assertIn('gpu_->begin(gridOptions.samplesPerChunk, adaptive, partial, halves, goesOn);', frame)
        self.assertIn('if (useGpu && halves)\n            gpu_->uploadPass(0, ', frame)
        self.assertEqual(frame.count('if (adaptive || halves)'), 2)
        stopped = frame[frame.index('            if (drained) {\n'):]
        stopped = stopped[:stopped.index('continue;')]
        self.assertIn('const bool known = !left && count % 2 == expected % 2;', stopped)
        # Half of what a range of samples gives a pixel is odd: ranges are of an even number, after the first sample.
        self.assertRegex((ROOT / 'xpu2/interactive/async_grid.h').read_text(encoding='utf-8'), r'U32 samplesPerChunk = [2468];')

    def test_the_cards_count_of_tiles_asked_for_starts_again_with_their_list(self):
        # A frame's begin() sets it back, but Rhea's light is launched before that where the scene was made again for an edit:
        # the old scene's count was read out of the new list, none of it written yet, and the session ended (0xC0000005).
        lane = (ROOT / 'xpu2/interactive/async_gpu.h').read_text(encoding='utf-8')
        made = lane[lane.index('    void prepareTextures(const cpu::Plan& plan) {'):]
        self.assertLess(made.index('fine_ = {};'), made.index('memset32(state_->pointer + offsetof(DeviceState, requestTail), 0, sizeof(U64) / 4);'))
        self.assertLess(made.index('offsetof(DeviceState, requestTail)'), made.index('fine_.requests = device('))
        abi = (ROOT / 'xpu2/interactive/async_gpu_abi.h').read_text(encoding='utf-8')
        self.assertIn('U64L requestTail;', abi)

    def test_realtime_asks_fewer_shadow_rays_and_a_render_what_its_scene_says(self):
        """cpu_scene.h realtimeLights: a realtime plan's first hits send one ray a lamp from two lamps on, and one to one of them,
        chosen by the trees at quality 0, from sixteen on; set once the lights are all there and before the trees are made. A
        finished render's plan never goes there."""
        text = (ROOT / 'xpu2/interactive/cpu_scene.h').read_text(encoding='utf-8')
        body = text.split('inline void realtimeLights(Plan& p){', 1)[1].split('\n// ', 1)[0]
        self.assertIn('unsigned each=2,one=16;const char* e=std::getenv("XPU2_SESSION_RT_LIGHTS");', body)
        self.assertIn('return lights::inTree(l);}', body)
        self.assertIn('if(lamps>=each)p.lightSamples=1;', body)
        self.assertIn('if(lamps>=one){p.lightSamplingMode=1;p.lightSamplingQuality=0;}', body)
        self.assertEqual(text.count('realtimeLights(*plan)'), 1)
        said, asked = text.index('plan->lightSamplingMode=unsigned(mode)'), text.index('if(plan->realtime)realtimeLights(*plan);')
        self.assertLess(said, asked)
        self.assertLess(text.rindex('plan->lights.push_back('), asked)
        self.assertLess(asked, text.index('buildLightTrees(*plan)'))

    def test_a_table_of_flakes_is_in_the_pool_once(self):
        # Half a MB for each paint of flakes, put there again by each step of its colour being pulled: after three the
        # materials' values were all made anew, and the card's scene with them.
        admission = (ROOT / 'xpu2/interactive/dwa_admission.h').read_text(encoding='utf-8')
        self.assertEqual(admission.count('glitterTables(maps->pool, '), 1)
        self.assertIn('const std::pair<int, float> which{seed, u.glitterFlakeRandomness};', admission)
        scene = (ROOT / 'xpu2/interactive/cpu_scene.h').read_text(encoding='utf-8')
        self.assertIn('textureContext.flakes=&plan->flakeTables;', scene)
        # Taken on with the pool they are in, and only then.
        taken = scene[scene.index('if(edited){plan->materialPool=previous->materialPool;'):][:400]
        self.assertIn('plan->flakeTables=previous->flakeTables;plan->labelTables=previous->labelTables;', taken)
        self.assertEqual(scene.count('previous->flakeTables'), 1)

    def test_rheas_probe_frames_are_gone_from_xpu2(self):
        # Off since 2026-11-22 ("probes off is better"), removed from XPU2 on 2026-12-12 (the user: "yes remove it"): no
        # persistent probes, planes or Delaunay triangulation (Delaunator's) compiled into the session; they stay in rhea/
        # for its research tools.
        session = (ROOT / 'xpu2/interactive/xpu2_session.cc').read_text(encoding='utf-8')
        for gone in ('XPU2_SESSION_RHEA_PROBES', 'rheaView.prepare(', 'rheaView.finish(', 'rheaView.absorbRest(', 'resetProbes', 'probesOn'):
            self.assertNotIn(gone, session)
        engine = (ROOT / 'rhea/rhea_realtime.h').read_text(encoding='utf-8')
        for gone in ('#include "persistent.h"', '#include "planes.h"', 'ProbeField field', 'BackPlane back'):
            self.assertNotIn(gone, engine)
        for header in ('object_warp.h', 'mesh_warp.h', 'view.h', 'bvd.h', 'scan.h', 'virtual_surface.h', 'rhea_cache.h'):
            text = (ROOT / 'rhea' / header).read_text(encoding='utf-8')
            for include in ('#include "persistent.h"', '#include "planes.h"', '#include "delaunay.h"'):
                self.assertNotIn(include, text, header)


if __name__ == '__main__':
    unittest.main()
