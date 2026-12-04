# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Host checks for typed persistent graph numeric controls."""
import json,sys,unittest,gc
from pathlib import Path
try:
    import modo
    from PySide2 import QtCore,QtGui,QtWidgets
except ImportError:raise unittest.SkipTest('Requires Modo Python/Qt')
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'kit/MoonRayForModo/python'))
from moonray_modo import nodes,properties
from moonray_modo.node_editor import Editor
from moonray_modo.node_widgets import key_of,VectorField
from test_node_editing import key_text,key_click

class NumericGraph(unittest.TestCase):
    def setUp(self):
        self.app=QtWidgets.QApplication.instance()
        self.item=modo.Scene().addMaterial(name='Numeric field validation')
        properties.write(self.item,{'node_graph':nodes.new(),'node_override':True})
        self.editor=Editor(self.item);self.editor.show();self.editor.items['surface'].setSelected(True)
        self.app.processEvents()
    def tearDown(self):
        self.editor.close();self.editor.deleteLater()
        QtCore.QCoreApplication.sendPostedEvents(None,QtCore.QEvent.DeferredDelete)
        modo.Scene().removeItems([self.item]);gc.collect()
    def field(self):return next(w for w in self.editor.numeric_fields if w.key=='metallic')
    def type_value(self,text):
        field=self.field();field.setFocus();field.selectAll();key_text(field.lineEdit(),text);return field
    def test_enter_commits_without_replacing_field_or_closing_editor(self):
        field=self.type_value('0.5');key_click(field.lineEdit(),QtCore.Qt.Key_Return);self.app.processEvents()
        self.assertEqual(self.editor.table.item(self.editor.table.currentRow(),0).text(),'metallic')
        self.assertEqual(self.editor.graph['nodes']['surface']['parameters']['metallic'],.5)
        self.assertIs(self.field(),field)
        self.assertIsNone(self.editor.table.itemDelegateForColumn(1).active_editor)
        # The current editor applies valid edits immediately and has a Close button, not Save.
        self.assertEqual(properties.read(self.item)['node_graph']['nodes']['surface']['parameters']['metallic'],.5)
        self.assertTrue(self.editor.isVisible())
        # Live material preview: on unless switched off by hand (material_preview.live_default).
        from moonray_modo.material_preview import live_default
        self.assertEqual(self.editor.material_preview.live.isChecked(),live_default())
    def test_draft_commits_pending_text_without_tab(self):
        field=self.type_value('0.5');draft=self.editor.preview_draft()
        self.assertEqual(draft['node_graph']['nodes']['surface']['parameters']['metallic'],.5)
        self.assertIs(self.field(),field)
    def test_first_override_receives_value_without_changing_base(self):
        self.editor.graph['overrides']=[{'name':'Override','node':'surface','enabled':True,'parameters':{},'inputs':{}}]
        self.editor.rebuild();self.editor.layers.setCurrentIndex(1)
        field=self.type_value('0.5');key_click(field.lineEdit(),QtCore.Qt.Key_Return);self.app.processEvents()
        self.assertEqual(self.editor.graph['overrides'][0]['parameters']['metallic'],.5)
        self.assertNotIn('metallic',self.editor.graph['nodes']['surface']['parameters'])
    def test_focus_change_commits_typed_value(self):
        field=self.type_value('0.5');self.editor.property_search.setFocus();self.app.processEvents()
        self.assertEqual(self.editor.graph['nodes']['surface']['parameters']['metallic'],.5)
        self.assertIs(self.field(),field)
    def test_color_swatch_uses_persistent_native_control_without_python_paint(self):
        delegate=self.editor.table.itemDelegateForColumn(1)
        self.assertNotIn('paint',type(delegate).__dict__)
        row=next(r for r in range(self.editor.table.rowCount()) if key_of(self.editor.table,r)=='metallic_color')
        cell=self.editor.table.item(row,1)
        field=self.editor.table.cellWidget(row,1)
        self.assertIsInstance(field,VectorField)
        self.assertIsInstance(field.swatch,QtWidgets.QPushButton)
        for spin,value in zip(field.spins,(.8,.1,.5)):spin.setValue(value)
        self.assertIn('#cc1a80',field.swatch.styleSheet())
        self.assertEqual(properties.read(self.item)['node_graph']['nodes']['surface']['parameters']['metallic_color'],[.8,.1,.5])
        self.assertIs(self.editor.table.cellWidget(row,1),field)
        self.editor.table.scrollToItem(cell)
        for _ in range(10):
            self.editor.table.viewport().repaint();self.app.processEvents();gc.collect()

    def test_file_icon_does_not_borrow_host_style(self):
        delegate=self.editor.table.itemDelegateForColumn(1)
        cell=QtWidgets.QTableWidgetItem('texture.exr')
        self.editor.style=lambda:(_ for _ in ()).throw(RuntimeError('Deleted host style'))
        delegate.decorate(cell,{'name':'file','type':'String'},'texture.exr')
        icon=cell.data(QtCore.Qt.DecorationRole)
        self.assertIsInstance(icon,QtGui.QIcon)
        self.assertFalse(icon.isNull())

    def test_preview_click_defers_capture_until_mouse_event_returns(self):
        panel=self.editor.material_preview;calls=[]
        panel.capture_snapshot=lambda:(calls.append('capture') or {'render_settings':{}})
        panel.renderer.submit=lambda *args:calls.append('submit')
        panel.viewer.start_requested.emit()
        self.assertEqual(calls,[])
        self.app.processEvents()
        self.assertEqual(calls,['capture','submit'])

if __name__=='__main__':unittest.main()
