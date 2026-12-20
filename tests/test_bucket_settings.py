# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Bucket controls are plugin launch settings, not native SceneVariables."""
import unittest,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"kit/MoonRayForModo/python"))
from moonray_modo import native,options,rdla
from test_compatibility_035 import scene

def persistent_session():
    """The persistent render session's class. It is a Qt object, and Qt comes with Modo; outside Modo a stand-in
    for the little of Qt the module touches when it is loaded lets what the class decides be tested without it."""
    try:
        from moonray_modo.persistent import Session
        return Session
    except ImportError:
        pass
    import types
    from unittest.mock import patch
    core=types.ModuleType('PySide2.QtCore')
    core.QObject=type('QObject',(),{'__init__':lambda self,*args,**kwargs:None})
    core.Signal=lambda *args,**kwargs:None
    core.Slot=lambda *args,**kwargs:(lambda function:function)
    core.QProcess=type('QProcess',(),{'MergedChannels':0,'NotRunning':0,'FailedToStart':0})
    core.QProcessEnvironment=type('QProcessEnvironment',(),{})
    # A thread that runs at once where it is started, then says it has finished (persistent._Rediff).
    class Finished:
        def __init__(self):self.slots=[]
        def connect(self,slot):self.slots.append(slot)
    class QThread:
        def __init__(self,*args,**kwargs):self.finished=Finished()
        def isRunning(self):return False
        def start(self):
            self.run()
            for slot in self.finished.slots:slot()
    core.QThread=QThread
    package=types.ModuleType('PySide2');package.QtCore=core
    with patch.dict(sys.modules,{'PySide2':package,'PySide2.QtCore':core}):
        from moonray_modo.persistent import Session
    # Loaded against the stand-in, the module must not be found by a test that wants the real Qt.
    sys.modules.pop('moonray_modo.persistent',None)
    return Session


class BucketSettings(unittest.TestCase):
    def test_auto_default_and_manual_choices(self):
        self.assertEqual(options.render_values({})['bucket_size'],0)
        for size in (0,32,64,128,256):
            self.assertEqual(options.render_values({'bucket_size':size})['bucket_size'],size)
        for size in (-1,16,100,512):
            with self.assertRaises(ValueError):options.render_values({'bucket_size':size})
    def test_bucket_option_is_not_exported_as_unknown_scene_attribute(self):
        value=scene();value['render_settings']={'bucket_size':64,'batch_tile_order':6}
        text=rdla.scene_text(value)
        self.assertNotIn('["bucket_size"]',text)
        self.assertIn('["progressive_tile_order"] = 6',text)

    def test_auto_order_follows_scheduler_without_rewriting_saved_settings(self):
        from unittest.mock import patch
        from moonray_modo import scene_settings
        settings = {}
        # Editing another setting persists the entire render group.
        size = next(e for e in scene_settings.FIELDS if e['key'] == 'bucket_size')
        scene_settings.put(settings, size, 2)
        value = dict(scene(), render_settings=settings['render'])
        for scheduling, mode, auto_xpu, expected in (
                ('windows', 'xpu', True, 6), ('linux', 'xpu', False, 4),
                ('linux', 'auto', True, 4), ('linux', 'auto', False, 6),
                ('linux', 'scalar', True, 6), ('linux', 'vectorized', True, 6),
                ('windows', 'auto', True, 6)):
            with self.subTest(scheduling=scheduling, mode=mode, auto_xpu=auto_xpu), \
                    patch.object(native, 'xpu_scheduling', return_value=scheduling), \
                    patch.object(native, 'auto_xpu', return_value=auto_xpu):
                text = rdla.scene_text(dict(value, execution_mode=mode))
                for key in ('progressive_tile_order', 'checkpoint_tile_order'):
                    self.assertIn('["%s"] = %d,' % (key, expected), text)
                self.assertEqual(settings['render']['batch_tile_order'], options.AUTO_TILE_ORDER)

    def test_saved_orders_and_existing_channel_indices_survive_schedule_changes(self):
        from unittest.mock import patch
        from moonray_modo import render_channels, scene_settings
        entry = next(e for e in scene_settings.FIELDS if e['key'] == 'batch_tile_order')
        self.assertEqual(render_channels.defaults()['batch_tile_order'], 9)
        for index, order in enumerate((4, 0, 1, 2, 3, 5, 6, 7, 8)):
            stored = {'render': {'batch_tile_order': order}}
            self.assertEqual(scene_settings.get(scene_settings.complete(stored), entry), index)
            from_channel = render_channels.overlay({}, {'batch_tile_order': index})
            self.assertEqual(from_channel['render']['batch_tile_order'], order)
            value = dict(scene(), execution_mode='xpu', render_settings=scene_settings.complete(stored)['render'])
            for schedule in ('linux', 'windows'):
                with self.subTest(schedule=schedule, order=order), patch.object(native, 'xpu_scheduling', return_value=schedule):
                    text = rdla.scene_text(value)
                    for key in ('progressive_tile_order', 'checkpoint_tile_order'):
                        self.assertIn('["%s"] = %d,' % (key, order), text)
        scene_settings.put(stored, entry, 9)
        with patch.object(native, 'xpu_scheduling', return_value='linux'):
            self.assertIn('["progressive_tile_order"] = 4,', rdla.scene_text(dict(scene(), execution_mode='xpu', render_settings=stored['render'])))
            self.assertIn('["progressive_tile_order"] = 4,', rdla.scene_text(dict(scene(), execution_mode='xpu')))
            self.assertIn('["progressive_tile_order"] = 6,', rdla.scene_text(dict(scene(), execution_mode='xpu', _xpu2=True)))

    def test_imported_authored_orders_survive_auto_and_yield_to_manual_choice(self):
        from unittest.mock import patch
        from moonray_modo import rdl_import
        record = dict(name='vars', type='SceneVariables', authored=['progressive_tile_order'],
                      attributes={'progressive_tile_order': 1, 'checkpoint_tile_order': 7})
        def imported():
            settings = rdl_import.plan({'version': 1, 'objects': [record]}, 'order.rdla')['settings']
            return dict(scene(), execution_mode='xpu', scene_variables=settings['scene_variables'])
        with patch.object(native, 'xpu_scheduling', return_value='linux'):
            text = rdla.scene_text(imported())
            self.assertIn('["progressive_tile_order"] = 1,', text)
            self.assertIn('["checkpoint_tile_order"] = 4,', text)
            record['authored'].append('checkpoint_tile_order')
            value = imported()
            self.assertIn('["checkpoint_tile_order"] = 7,', rdla.scene_text(value))
            value['render_settings'] = {'batch_tile_order': 6}
            text = rdla.scene_text(value)
            for key in options.TILE_ORDER_ATTRIBUTES:
                self.assertIn('["%s"] = 6,' % key, text)
                self.assertEqual(text.count('["%s"]' % key), 1)

    def test_schedule_change_restarts_only_native_xpu_on_next_request(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        Session=persistent_session()
        for mode, override, xpu2, expected in (
                ('xpu',None,False,'restart'), ('auto',None,False,'restart'),
                ('auto','vectorized',False,'dispatch'), ('scalar',None,False,'dispatch'),
                ('xpu',None,True,'dispatch')):
            with self.subTest(mode=mode, override=override, xpu2=xpu2), \
                    patch.object(native,'xpu_scheduling',return_value='linux'), \
                    patch.object(native,'xpu2',return_value=xpu2):
                calls=[]
                state=SimpleNamespace(running=lambda:True, signature=('runtime',0,mode,0,override)+native.source_switches()+(xpu2,),
                    stopping=False, sent=None, xpu2_active=xpu2, xpu2_isa=native.cpu_instruction_set(),
                    xpu_scheduling='windows', process=SimpleNamespace(kill=lambda:calls.append('restart')),
                    _dispatch=lambda:calls.append('dispatch'), idle=SimpleNamespace(cancel=lambda:None))
                Session.submit(state,'scene','runtime',0,mode,1,moonray_mode=override)
                self.assertEqual(calls,[expected])
                state.stopping=False
                state.xpu_scheduling='linux'
                Session.submit(state,'scene','runtime',0,mode,2,moonray_mode=override)
                self.assertEqual(calls,[expected,'dispatch'])
                # Changing preview policy restarts native Linux XPU only.
                with patch.object(native,'linux_xpu_previews',return_value='periodic'):
                    Session.submit(state,'scene','runtime',0,mode,3,moonray_mode=override)
                    self.assertEqual(calls[-1],expected)
                    state.stopping=False
                    state.linux_xpu_previews='periodic'
                    Session.submit(state,'scene','runtime',0,mode,4,moonray_mode=override)
                    self.assertEqual(calls[-1],'dispatch')
                    state.xpu_scheduling='windows'
                    state.linux_xpu_previews='limited'
                    with patch.object(native,'xpu_scheduling',return_value='windows'):
                        Session.submit(state,'scene','runtime',0,mode,5,moonray_mode=override)
                        self.assertEqual(calls[-1],'dispatch')

    def test_changing_manual_size_restarts_persistent_process(self):
        from types import SimpleNamespace
        Session=persistent_session()
        calls=[]
        state=SimpleNamespace(running=lambda:True,signature=('runtime',0,'auto',0,None)+native.source_switches()+(native.xpu2(),),
            stopping=False,sent=None,process=SimpleNamespace(kill=lambda:calls.append('restart')),
            _dispatch=lambda:calls.append('dispatch'),idle=SimpleNamespace(cancel=lambda:None))
        Session.submit(state,'scene','runtime',0,'auto',1,0)
        self.assertEqual(calls,['dispatch'])
        Session.submit(state,'scene','runtime',0,'auto',2,64)
        self.assertEqual(calls,['dispatch','restart'])
        self.assertEqual(state.latest['bucket_size'],64)


class ImportantFirstUnderLinux(unittest.TestCase):
    """The user, 2026-12-19: "for the linux/windows scheduling, if linux is set, important parts first should be greyed
    out. if windows, activatable". Linux XPU scheduling renders MoonRay XPU in MoonRay's own tile order
    (modo_xpu_scheduling.h: modoGroupedTiles), which leaves Important Parts First out; Vector and Scalar still use it."""
    def test_greyed_under_linux_in_xpu_or_auto(self):
        import re
        kit=Path(__file__).resolve().parents[1]/'kit/MoonRayForModo'
        form=(kit/'lxserv/moonray_render_settings.py').read_text(encoding='utf-8')
        self.assertTrue(re.search(r"entry\['key'\]=='important_first':[\s\S]*?if native\.xpu_scheduling\(\)=='linux' and str\(mode or 'auto'\) in \('xpu','auto'\):return False",form))
        prefs=(kit/'lxserv/moonray_preferences.py').read_text(encoding='utf-8')
        self.assertIn("choice('xpu_scheduling',XPU_SCHEDULING_CHOICES,render_settings_changed)",prefs)
        header=(Path(__file__).resolve().parents[1]/'native-port/modo_xpu_scheduling.h').read_text(encoding='utf-8')
        self.assertIn('if (!xpu) return true;',header)
