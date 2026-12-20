# SPDX-License-Identifier: Apache-2.0
"""Selection happens before starting the native renderer, including from a saved preference."""
import hashlib
import json
import runpy
from types import SimpleNamespace
from xml.etree import ElementTree
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/python'))
from moonray_modo import cpu_isa, native, render_package


class NativeIsa(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.fast = self.root / 'avx2'
        self.fast.mkdir()
        (self.root / 'moonray.exe').touch()
        for name in ('moonray.exe', 'librendering_rndr.dll', 'libscene_rdl2.dll', 'modo-session.json'):
            (self.fast / name).touch()
        self.marker = self.fast / 'modo-avx2.json'
        self.marker.write_text(json.dumps(dict(isa='avx2', xpu=False)))
        capability = patch.object(cpu_isa, 'avx2_supported', return_value=True)
        self.supported = capability.start()
        self.addCleanup(capability.stop)
        self.addCleanup(native._RECENT.clear)
        self.addCleanup(native._AVX_ONLY.clear)
        # No test should write to the user's actual Modo settings.
        modules = patch.dict(sys.modules, {'PySide2': None})
        modules.start()
        self.addCleanup(modules.stop)
        for cache in ('_DEFAULT_RUNTIME', '_SETTINGS_HELD'):
            isolated = patch.object(native, cache, {})
            isolated.start()
            self.addCleanup(isolated.stop)

    def choose_avx2(self):
        """A user who chose AVX2 (General > Processor; AVX is the default), where the tests run without Qt's settings
        store."""
        original = native.settings_value
        chosen = patch.object(native, 'settings_value', side_effect=lambda key, *a, **k: 'avx2' if key == 'cpu_isa'
                              else original(key, *a, **k))
        chosen.start()
        self.addCleanup(chosen.stop)

    def preference_command(self, name='moonray.pref.cpuIsa'):
        """Run the kit's registered Modo command with a private settings store."""
        import moonray_modo
        store = {}

        class Settings:
            def __init__(self, *args): pass
            def value(self, key, default=None): return store.get(key, default)
            def setValue(self, key, value): store[key] = value

        commands = {}
        self.refreshes = []
        followed = SimpleNamespace(Followed=type('Followed', (), {}), NAME='test',
                                   notify=lambda: self.refreshes.append(store.get('cpu_isa', store.get('xpu_scheduling'))))
        sys.modules['moonray_modo.property_notifications'] = followed
        qt = SimpleNamespace(QtCore=SimpleNamespace(QSettings=Settings), QtWidgets=SimpleNamespace(QDialog=object))
        lx = SimpleNamespace(bless=lambda cls, name: commands.update({name: cls}),
                             object=SimpleNamespace(ValueArray=lambda query: query))
        lxu = SimpleNamespace(command=SimpleNamespace(BasicCommand=object))
        sys.modules.update({'PySide2': qt, 'lx': lx, 'lxu': lxu, 'lxu.command': lxu.command,
                            'lxifc': SimpleNamespace(UIValueHints=object)})
        sys.modules.pop('moonray_modo.preferences', None)
        for attr, value in [('property_notifications', followed), ('preferences', None)]:
            stub = patch.object(moonray_modo, attr, value, create=True)
            stub.start()
            self.addCleanup(stub.stop)
        installation = patch.object(native, 'installation_id', return_value='')
        installation.start()
        self.addCleanup(installation.stop)
        kit = Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo'
        runpy.run_path(str(kit / 'lxserv/moonray_preferences.py'))
        sheets = {sheet.get('key'): sheet for sheet in ElementTree.parse(kit / 'preferences.cfg')
                  .findall("./atom[@type='Attributes']/hash[@type='Sheet']")}
        page = sheets['MoonRayPreferences:sheet']
        self.assertEqual(page.findtext("atom[@type='Filter']"), 'prefs/moonray/general:filterPreset')
        self.assertIsNotNone(page.find("list[@val='sub MoonRayProcessor:sheet']"))
        control = sheets['MoonRayProcessor:sheet'].find("list[@val='cmd moonray.pref.cpuIsa ?']")
        self.assertEqual(control.findtext("atom[@type='Label']"), 'CPU instruction set')
        self.sheets = sheets
        return object.__new__(commands[name]), store

    def test_linux_xpu_preview_modes_migrate_and_round_trip(self):
        command, store = self.preference_command('moonray.pref.linuxXpuPreviews')
        page = self.sheets['MoonRaySourceOverrides:sheet']
        self.assertIsNotNone(page.find("list[@val='cmd moonray.pref.linuxXpuPreviews ?']"))
        values = []
        query = SimpleNamespace(AddInt=values.append)
        self.assertEqual(command.listed()[1], ('limited', 'Progressive (2 fps, default)'))
        for legacy, expected in ((None, 1), ('false', 0), ('true', 1)):
            if legacy is not None:
                store['linux_xpu_completed_only'] = legacy
            native.settings_forget()
            command.cmd_Query(0, query)
            self.assertEqual(values[-1], expected)
            env = native.environment(self.root)
            self.assertEqual(env['MOONRAY_MODO_LINUX_XPU_LIMIT_PREVIEWS'], str(expected))
            self.assertEqual(env['MOONRAY_MODO_LINUX_XPU_COMPLETED_ONLY'], '0')
        for index in (0, 1, 2, 1):
            command.dyna_Int = lambda _: index
            command.basic_Execute(None, 0)
            command.cmd_Query(0, query)
            self.assertEqual(values[-1], index)
            policy = ('periodic', 'limited', 'completed')[index]
            self.assertEqual(store['linux_xpu_previews'], policy)
            env = native.environment(self.root)
            self.assertEqual(env['MOONRAY_MODO_LINUX_XPU_LIMIT_PREVIEWS'], str(int(index == 1)))
            self.assertEqual(env['MOONRAY_MODO_LINUX_XPU_COMPLETED_ONLY'], str(int(index == 2)))
            self.assertEqual(native.linux_xpu_previews_from_env(env), policy)
            self.assertEqual(native.xpu_scheduling(), 'windows')

    def test_headless_kit_defaults_to_limited_and_honours_preview_flags(self):
        flags = {}
        self.assertEqual(native.linux_xpu_previews_from_env(flags), 'limited')
        flags['MOONRAY_MODO_LINUX_XPU_LIMIT_PREVIEWS'] = '0'
        self.assertEqual(native.linux_xpu_previews_from_env(flags), 'periodic')
        flags['MOONRAY_MODO_LINUX_XPU_LIMIT_PREVIEWS'] = '1'
        self.assertEqual(native.linux_xpu_previews_from_env(flags), 'limited')
        flags['MOONRAY_MODO_LINUX_XPU_COMPLETED_ONLY'] = '1'
        self.assertEqual(native.linux_xpu_previews_from_env(flags), 'completed')

    def test_xpu_page_defaults_to_windows_and_remembers_linux(self):
        command, store = self.preference_command('moonray.pref.xpuScheduling')
        page = self.sheets['MoonRayXPUPage:sheet']
        self.assertEqual(page.findtext("atom[@type='Filter']"), 'prefs/moonray/xpu:filterPreset')
        self.assertIsNotNone(page.find("list[@val='sub MoonRayXPU:sheet']"))
        control = self.sheets['MoonRayXPU:sheet'].find("list[@val='cmd moonray.pref.xpuScheduling ?']")
        self.assertEqual(control.findtext("atom[@type='Label']"), 'XPU scheduling')
        self.assertEqual(command.listed(), (('windows', 'Windows'), ('linux', 'Linux')))
        values = []
        query = SimpleNamespace(AddInt=values.append)
        command.cmd_Query(0, query)
        self.assertEqual(values, [0])
        self.assertEqual(native.xpu_scheduling(), 'windows')
        for index, expected in ((1, 'linux'), (0, 'windows')):
            command.dyna_Int = lambda _: index
            command.basic_Execute(None, 0)
            command.cmd_Query(0, query)
            self.assertEqual(values[-1], index)
            # The Render item's form told to look again: it greys Important Parts First under Linux (e09a494d).
            self.assertEqual(self.refreshes[-1], expected)
            self.assertEqual(store['xpu_scheduling'], expected)
            self.assertEqual(native.xpu_scheduling(), expected)
            self.assertEqual(native.environment(self.root)['MOONRAY_MODO_XPU_SCHEDULING'], expected)
            self.assertEqual(render_package.switches_now(self.root)['MOONRAY_MODO_XPU_SCHEDULING'], expected)
        store['xpu_scheduling'] = 'unknown'
        native.settings_forget()
        command.cmd_Query(0, query)
        self.assertEqual(values[-1], 0)
        self.assertEqual(native.xpu_scheduling(), 'windows')

    def test_general_preference_detects_and_keeps_avx_until_explicit_reselection(self):
        self.supported.return_value = False
        command, store = self.preference_command()
        self.assertEqual(command.listed(), (('avx2', 'AVX2'), ('avx', 'AVX')))
        values = []
        query = SimpleNamespace(AddInt=values.append)
        command.cmd_Query(0, query)
        self.assertEqual(values, [1])
        self.assertEqual(store['cpu_isa'], 'avx')
        command.dyna_Int = lambda index: 0
        command.basic_Execute(None, 0)
        self.assertEqual(native.find_runtime(self.fast), self.root)
        self.assertEqual(store['cpu_isa'], 'avx')
        # A later launch on a CPU with AVX2 should still honor the saved AVX choice.
        native.settings_forget()
        native._RECENT.clear()
        self.supported.return_value = True
        self.assertEqual(native.find_runtime(self.root), self.root)
        command.basic_Execute(None, 0)
        command.cmd_Query(0, query)
        self.assertEqual(values[-1], 0)
        self.assertEqual(native.find_runtime(self.root), self.fast)

    def test_general_preference_updates_runtime_and_recovers_from_failed_start(self):
        command, store = self.preference_command()
        with patch.object(native, '_default_runtime', side_effect=lambda: str(native.find_runtime(self.root))), \
                patch.dict('os.environ', MOONRAY_MODO_RUNTIME=''):
            # AVX until AVX2 is chosen, even on a processor that has it; then AVX2, kept.
            self.assertEqual(native.default_runtime(), str(self.root))
            self.assertEqual(store['cpu_isa'], 'avx')
            command.dyna_Int = lambda index: 0
            command.basic_Execute(None, 0)
            self.assertEqual(native.default_runtime(), str(self.fast))
            self.assertEqual(store['cpu_isa'], 'avx2')
            command.dyna_Int = lambda index: 1
            command.basic_Execute(None, 0)
            self.assertEqual(native.find_runtime(self.fast), self.root)
            self.assertEqual(native.default_runtime(), str(self.root))
            command.dyna_Int = lambda index: 0
            command.basic_Execute(None, 0)
            self.assertEqual(native.default_runtime(), str(self.fast))
            self.refreshes.clear()
            self.assertEqual(native.retry_avx(self.fast, 0xc000001d), self.root)
            self.assertEqual(self.refreshes, ['avx'])
            self.assertEqual(store['cpu_isa'], 'avx')
            self.assertEqual(native.default_runtime(), str(self.root))
            command.basic_Execute(None, 0)
            self.assertEqual(native.default_runtime(), str(self.fast))

    def test_avx_by_default_and_avx2_once_chosen(self):
        # The user, 2026-12-19: "make the avx build default since it works for everyone".
        self.assertEqual(native.find_runtime(self.root), self.root)
        self.assertEqual(native.tool('moonray.exe', self.root), self.root / 'moonray.exe')
        self.choose_avx2()
        self.assertEqual(native.find_runtime(self.root), self.fast)
        self.assertEqual(native.find_runtime(self.root / 'moonray.exe'), self.fast)
        self.assertEqual(native.tool('moonray.exe', self.root), self.fast / 'moonray.exe')
        self.assertEqual(cpu_isa.portable_root(self.fast), self.root)

    def test_avx_only_host_and_saved_fast_path(self):
        self.supported.return_value = False
        self.assertEqual(native.find_runtime(self.root), self.root)
        self.assertEqual(native.find_runtime(self.fast / 'moonray.exe'), self.root)
        with patch.dict('os.environ', MOONRAY_MODO_RUNTIME=str(self.fast)):
            self.assertEqual(native.default_runtime(), str(self.root))

    def test_fast_dso_search_excludes_parent_plugins(self):
        self.choose_avx2()
        (self.root / 'rdl2dso').mkdir()
        env = native.environment(native.find_runtime(self.root))
        self.assertEqual(env['RDL2_DSO_PATH'], str(self.fast))
        self.assertEqual(env['REZ_MOONRAY_ROOT'], str(self.fast))

    def test_failed_start_retries_same_xpu_request_silently(self):
        from test_bucket_settings import persistent_session
        session = persistent_session()
        launched = []
        request = dict(runtime=self.fast, mode='xpu', id=3)
        state = SimpleNamespace(closed=False, stopping=False, latest=request, signature=(str(self.fast),),
                                _launch=lambda: launched.append((request['runtime'], request['mode'], request['id'])), _release_mappings=lambda: None)
        timer = SimpleNamespace(singleShot=lambda delay, callback: callback())
        with patch.object(session._retry_avx.__globals__['QtCore'], 'QTimer', timer, create=True):
            self.assertTrue(session._retry_avx(state, None))
            state.signature = (str(self.root),)
            self.assertFalse(session._retry_avx(state, None))
        self.assertEqual(launched, [(self.root, 'xpu', 3)])

    def xpu2_pair(self):
        directory = self.root / 'runtime-xpu2'
        directory.mkdir()
        base, fast, geom = (directory / name for name in
                            (cpu_isa.XPU2_AVX, cpu_isa.XPU2_AVX2, cpu_isa.XPU2_GEOM_AVX2))
        for path in (base, fast, geom):
            path.write_bytes(path.name.encode())
        manifest = dict(executable_sha256=hashlib.sha256(base.read_bytes()).hexdigest(),
                        avx2={p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (fast, geom)})
        (directory / 'xpu2-runtime.json').write_text(json.dumps(manifest))
        location = patch.object(native, 'xpu2_runtime', return_value=directory)
        location.start()
        self.addCleanup(location.stop)
        return base, fast, geom

    def test_xpu2_uses_detected_and_explicit_general_preference(self):
        base, fast, geom = self.xpu2_pair()
        command, store = self.preference_command()
        self.supported.return_value = False
        self.assertEqual(native.xpu2_program(), base)
        self.assertEqual(store['cpu_isa'], 'avx')
        self.supported.return_value = True
        native.settings_forget()
        self.assertEqual(native.xpu2_program(), base)
        command.dyna_Int = lambda index: 0
        command.basic_Execute(None, 0)
        self.assertEqual(native.xpu2_program(), fast)
        command.dyna_Int = lambda index: 1
        command.basic_Execute(None, 0)
        self.assertEqual(native.xpu2_program(), base)

    def test_xpu2_legacy_and_incomplete_runtime_stays_on_avx(self):
        self.choose_avx2()
        base, fast, geom = self.xpu2_pair()
        for path in (fast, geom, base, base.parent / 'xpu2-runtime.json'):
            self.assertEqual(native.xpu2_program(), fast)
            contents = path.read_bytes()
            path.write_bytes(b'broken')
            self.assertEqual(native.xpu2_program(), base)
            path.unlink()
            self.assertEqual(native.xpu2_program(), base)
            path.write_bytes(contents)

    def test_xpu2_native_parity_check_never_compares_avx_with_itself(self):
        base, fast, geom = self.xpu2_pair()
        validation = Path(__file__).resolve().parents[1] / 'xpu2/interactive/validate.py'
        check = runpy.run_path(str(validation))['check_isa']
        args = SimpleNamespace(runtime=base.parent, check='isa', env=[])
        launched = []

        def render(args, folder, exe, env):
            self.assertEqual(env['XPU2_SESSION_MODE'], '0')
            self.assertEqual(env['XPU2_SESSION_GEOMETRY_CACHE'], '0')
            launched.append(exe)
            return (8, 8, 3, [1.0] * 192), {}

        with patch.dict(check.__globals__, render=render):
            self.supported.return_value = False
            self.assertFalse(check(args, self.root)['passed'])
            self.supported.return_value = True
            self.assertTrue(check(args, self.root)['passed'])
            geom.unlink()
            self.assertFalse(check(args, self.root)['passed'])
        self.assertEqual(launched, [base, fast])

    def test_xpu2_avx_retry_keeps_engine_scene_and_general_preference(self):
        from test_bucket_settings import persistent_session
        session = persistent_session()
        base, fast, geom = self.xpu2_pair()
        command, store = self.preference_command()
        command.dyna_Int = lambda index: 0  # AVX2 chosen (AVX is the default)
        command.basic_Execute(None, 0)
        launched = []
        request = dict(runtime=self.fast, mode='xpu', id=7, text='same scene')
        state = SimpleNamespace(closed=False, stopping=False, latest=request, signature=(str(self.fast),),
                                xpu2_active=True, process=SimpleNamespace(program=lambda: str(native.xpu2_program())),
                                _launch=lambda: launched.append((native.xpu2_program(), request.copy())),
                                _release_mappings=lambda: None)
        timer = SimpleNamespace(singleShot=lambda delay, callback: callback())
        with patch.object(session._retry_avx.__globals__['QtCore'], 'QTimer', timer, create=True):
            for code in (1, 2, 0xc0000005):
                self.assertFalse(session._retry_avx(state, code))
            self.assertEqual(native.xpu2_program(), fast)
            self.assertTrue(session._retry_avx(state, -1073741795))
            self.assertFalse(session._retry_avx(state, None))
        self.assertEqual(launched, [(base, dict(runtime=self.root, mode='xpu', id=7, text='same scene', _avx_retry=True))])
        self.assertEqual(store['cpu_isa'], 'avx')
        self.assertEqual(native.find_runtime(self.root), self.root)
        command.dyna_Int = lambda index: 0
        command.basic_Execute(None, 0)
        self.assertEqual(native.xpu2_program(), fast)
        self.assertTrue(native.retry_xpu2_avx(fast, None))
        self.assertEqual(native.xpu2_program(), base)

    def test_xpu2_restarts_after_cpu_change_with_avx_only_moonray_folder(self):
        self.choose_avx2()
        from test_bucket_settings import persistent_session
        session = persistent_session()
        calls = []
        state = SimpleNamespace(running=lambda: True, signature=(str(self.root), 0, 'auto', 0, None) +
                                native.source_switches() + (native.xpu2(),), stopping=False, sent=None,
                                xpu2_active=True, xpu2_isa='avx2', idle=SimpleNamespace(cancel=lambda: None),
                                process=SimpleNamespace(kill=lambda: calls.append('restart')),
                                _dispatch=lambda: calls.append('dispatch'))
        session.submit(state, 'one', self.root, 0, 'auto', 1)
        self.supported.return_value = False
        session.submit(state, 'two', self.root, 0, 'auto', 2)
        self.assertEqual(calls, ['dispatch', 'restart'])

    def test_missing_saved_executable_uses_portable_parent(self):
        (self.fast / 'moonray.exe').unlink()
        self.assertEqual(native.find_runtime(self.fast), self.root)
        self.assertEqual(native.find_runtime(self.fast / 'moonray.exe'), self.root)

    def test_partial_or_unpaired_fast_runtime(self):
        self.marker.write_text('{')
        self.assertEqual(cpu_isa.select(self.root), self.root)
        self.marker.unlink()
        self.assertEqual(cpu_isa.select(self.fast), self.root)
        self.marker.write_text(json.dumps(dict(isa='avx2', xpu=False)))
        (self.fast / 'librendering_rndr.dll').unlink()
        self.assertEqual(cpu_isa.select(self.root), self.root)
        (self.root / 'moonray.exe').unlink()
        self.supported.return_value = False
        with self.assertRaises(ValueError):
            native.find_runtime(self.fast)

    def test_silent_loader_retry_keeps_avx_for_the_session(self):
        self.choose_avx2()
        self.assertEqual(native.find_runtime(self.root), self.fast)
        self.assertIsNone(native.retry_avx(self.fast, 1))
        self.assertIsNone(native.retry_avx(self.fast, 0xc0000005))
        self.assertEqual(native.find_runtime(self.root), self.fast)
        self.assertEqual(native.retry_avx(self.fast, -1073741795), self.root)
        self.assertEqual(native.find_runtime(self.fast), self.root)
        self.assertEqual(native.find_runtime(self.root), self.root)
        self.assertIsNone(native.retry_avx(self.root, 0xc000001d))
        self.assertIsNone(native.retry_avx(self.root, None))

    def test_gpu_support_must_match(self):
        for directory in (self.root, self.fast):
            (directory / 'shaders').mkdir()
            (directory / 'shaders/OptixGPUPrograms.ptx').touch()
            self.assertEqual(cpu_isa.select(self.root), self.root)
        self.marker.write_text(json.dumps(dict(isa='avx2', xpu=True)))
        self.assertEqual(cpu_isa.select(self.root), self.fast)
        (self.fast / 'shaders/OptixGPUPrograms.ptx').unlink()
        self.assertEqual(cpu_isa.select(self.root), self.root)

    def test_portable_render_script_probes_before_dso_search(self):
        text = render_package.render_bat([], 'runtime', 'xpu', {})
        self.assertLess(text.index('modo_cpu_isa.exe'), text.index('RDL2_DSO_PATH'))
        self.assertIn(r'&& set "RUNTIME=%RUNTIME%\avx2"', text)


if __name__ == '__main__':
    unittest.main()
