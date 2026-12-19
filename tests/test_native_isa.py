# SPDX-License-Identifier: Apache-2.0
"""Selection happens before starting the native renderer, including from a saved preference."""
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

    def preference_command(self):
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
                                   notify=lambda: self.refreshes.append(store['cpu_isa']))
        sys.modules['moonray_modo.property_notifications'] = followed
        qt = SimpleNamespace(QtCore=SimpleNamespace(QSettings=Settings), QtWidgets=SimpleNamespace(QDialog=object))
        lx = SimpleNamespace(bless=lambda cls, name: commands.update({name: cls}),
                             object=SimpleNamespace(ValueArray=lambda query: query))
        lxu = SimpleNamespace(command=SimpleNamespace(BasicCommand=object))
        sys.modules.update({'PySide2': qt, 'lx': lx, 'lxu': lxu, 'lxu.command': lxu.command,
                            'lxifc': SimpleNamespace(UIValueHints=object)})
        sys.modules.pop('moonray_modo.preferences', None)
        for name, value in [('property_notifications', followed), ('preferences', None)]:
            stub = patch.object(moonray_modo, name, value, create=True)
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
        command = object.__new__(commands['moonray.pref.cpuIsa'])
        return command, store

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

    def test_avx2_by_default(self):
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
