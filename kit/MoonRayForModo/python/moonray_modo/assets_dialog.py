# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Input color rules and renderer texture budget."""
from PySide2 import QtWidgets
from . import editor_style
from .assets import values

class AssetsDialog(QtWidgets.QDialog):
    def __init__(self,settings,parent=None):
        super().__init__(parent);editor_style.window(self,'MoonRay input color and assets',(850,560));v=values(settings)
        layout,foot=editor_style.laid(self);layout.addWidget(editor_style.words('Color','section'));form=editor_style.form(layout)
        layout.addWidget(editor_style.words('Modo colors and texture graphs are interpreted in linear Rec.709, then color outputs convert to the selected render primaries. EXRs retain the render working space. Normal, bump, UV and mask values remain data.'))
        self.working=editor_style.roomy(QtWidgets.QComboBox());self.working.addItem('Linear Rec.709','rec709');self.working.addItem('ACEScg (AP1, D60)','acescg');self.working.setCurrentIndex(max(0,self.working.findData(v['working_space'])));form.addRow('Render working space',self.working)
        self.config=QtWidgets.QLineEdit(v['config'])
        button=QtWidgets.QPushButton('Choose OCIO config…');button.clicked.connect(self.browse_config);form.addRow('Input OCIO config',editor_style.row((self.config,1),button))
        self.linear=QtWidgets.QLineEdit(v['linear_space']);form.addRow('Config name for linear Rec.709',self.linear)
        self.cache=QtWidgets.QSpinBox();self.cache.setRange(64,131072);self.cache.setSuffix(' MB');self.cache.setValue(v['texture_cache_mb'])
        maintain=QtWidgets.QPushButton('Manage on-disk texture cache…');maintain.clicked.connect(self.maintain);form.addRow('Renderer texture cache',editor_style.row((self.cache,1),maintain))
        layout.addWidget(editor_style.words('Color spaces of single files','section'))
        layout.addWidget(editor_style.words('Per-file color-space overrides (supports &lt;UDIM&gt;). Use raw for data, sRGB for display-referred color, or an OCIO color-space name.'))
        self.table=editor_style.table(QtWidgets.QTableWidget(0,2));self.table.setHorizontalHeaderLabels(['Texture path','Input color space']);self.table.horizontalHeader().setSectionResizeMode(0,QtWidgets.QHeaderView.Stretch);layout.addWidget(self.table,1)
        row=QtWidgets.QHBoxLayout();layout.addLayout(row)
        add=QtWidgets.QPushButton('Add texture rule…');add.clicked.connect(self.browse_texture);row.addWidget(add)
        remove=QtWidgets.QPushButton('Remove selected rule');remove.clicked.connect(lambda:self.table.removeRow(self.table.currentRow()));row.addWidget(remove);row.addStretch(1)
        for rule in v['rules']:self.add(rule['path'],rule['space'])
        editor_style.answers(self,foot,'Save')
    def maintain(self):
        from .texture_cache import summary,trim
        count,size=summary()
        limit,ok=QtWidgets.QInputDialog.getInt(self,'Texture cache','Keep completed cache under MB (currently %d files, %.1f MB). Only files older than seven days are eligible.'%(count,size/1048576),10240,0,1048576)
        if ok:
            removed,remaining=trim(limit)
            QtWidgets.QMessageBox.information(self,'Texture cache','Removed %d old cache files; %.1f MB remain. Source textures are preserved.'%(removed,remaining/1048576))
    def add(self,path,space):
        row=self.table.rowCount();self.table.insertRow(row)
        for col,value in enumerate((path,space)):self.table.setItem(row,col,QtWidgets.QTableWidgetItem(value))
    def browse_texture(self):
        path,_=QtWidgets.QFileDialog.getOpenFileName(self,'Texture','','Images (*.*)')
        if path:self.add(path,'sRGB')
    def browse_config(self):
        path,_=QtWidgets.QFileDialog.getOpenFileName(self,'Input color configuration','','OCIO (*.ocio)')
        if path:self.config.setText(path)
    def accept(self):
        try:self.entries=values({'working_space':self.working.currentData(),'config':self.config.text().strip(),'linear_space':self.linear.text().strip(),'texture_cache_mb':self.cache.value(),'rules':[{'path':self.table.item(r,0).text().strip(),'space':self.table.item(r,1).text().strip()} for r in range(self.table.rowCount())]})
        except ValueError as exc:QtWidgets.QMessageBox.warning(self,'Input color',str(exc));return
        super().accept()
