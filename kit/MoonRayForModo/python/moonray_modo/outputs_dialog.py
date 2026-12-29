# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Named output editor with explicit precision and filtering controls."""
from PySide2 import QtCore, QtGui, QtWidgets
from . import editor_style
from . import outputs
from . import terminal

class OutputsDialog(QtWidgets.QDialog):
    def __init__(self,entries,parent=None):
        super().__init__(parent);editor_style.window(self,'Light path expressions and named outputs',(1040,500))
        layout,foot=editor_style.laid(self)
        layout.addWidget(editor_style.words('Add named channels to the final EXR. LPE uses MoonRay expressions; Material AOV uses its native expression. Cryptomatte supports object, material and asset categories with a matching runtime. Each category uses a separate EXR part, a manifest and 32-bit channels. Volume coverage is not available. Motion vectors require motion samples.'))
        top=QtWidgets.QHBoxLayout();layout.addLayout(top)
        # The light paths most often wanted, each added as an output ready to render.
        preset=QtWidgets.QPushButton('Add light path preset');preset.setObjectName('menu');presets=QtWidgets.QMenu(preset)
        for label,name,expression in outputs.PRESETS:
            action=QtWidgets.QAction(label,presets);action.setToolTip(expression)
            action.triggered.connect(lambda checked=False,n=name,e=expression:self.add({'name':self.free(n),'kind':'lpe','expression':e}))
            presets.addAction(action)
        presets.setToolTipsVisible(True);preset.setMenu(presets);top.addWidget(preset)
        group=QtWidgets.QPushButton('Add light-group output...');group.clicked.connect(self.light_group);top.addWidget(group)
        seen=QtWidgets.QPushButton('Add visibility output...');seen.clicked.connect(self.visibility);top.addWidget(seen);top.addStretch(1)
        self.table=editor_style.table(QtWidgets.QTableWidget(0,8));self.table.setHorizontalHeaderLabels(['Name','Type','Expression','Precision','Filter','EXR part','Crypto depth','Crypto category']);layout.addWidget(self.table,1)
        # Wide enough for the longer types' names, such as Visibility (light reaching a point).
        self.table.setColumnWidth(1,240);self.table.setColumnWidth(2,220)
        row=QtWidgets.QHBoxLayout();layout.addLayout(row)
        add=QtWidgets.QPushButton('Add output');add.clicked.connect(lambda:self.add({'name':'pass_'+str(self.table.rowCount()+1),'kind':'lpe','expression':'diffuse'}));row.addWidget(add)
        remove=QtWidgets.QPushButton('Remove selected');remove.clicked.connect(lambda:self.table.removeRow(self.table.currentRow()));row.addWidget(remove)
        self.problem=editor_style.words('');foot.addWidget(self.problem,1);editor_style.answers(self,foot,'Save')
        for entry in entries:self.add(entry)
        self.table.itemChanged.connect(lambda item:self.check())
        self.native_button=QtWidgets.QPushButton('Check with MoonRay');self.native_button.clicked.connect(self.check_native);row.addWidget(self.native_button);row.addStretch(1)
        self._native_process=None;self._native_job=None;self._native_log=bytearray();self._native_closing=False
        self._native_timer=QtCore.QTimer(self);self._native_timer.setSingleShot(True);self._native_timer.timeout.connect(self.native_timeout)
        self.check()
    def say(self,text,kind='note'):
        """What became of the expressions, at the foot (editor_style.words)."""
        self.problem.setText(text);editor_style.words(self.problem,kind)
    @staticmethod
    def mark(cell,wrong):
        """An expression in the colour of its state."""
        cell.setForeground(QtGui.QBrush(QtGui.QColor(editor_style.BAD if wrong else editor_style.TEXT)))
    def free(self,name):
        """The name, or the name with a number after it where an output already has it."""
        taken={self.table.item(row,0).text() for row in range(self.table.rowCount()) if self.table.item(row,0)}
        number,made=1,name
        while made in taken:number+=1;made='%s_%d'%(name,number)
        return made
    def check(self):
        """Mark each light path expression that is not written as one, and say what is wrong with the first."""
        if not hasattr(self,'problem'):return
        first=''
        for row in range(self.table.rowCount()):
            cell,kind=self.table.item(row,2),self.table.cellWidget(row,1)
            if cell is None or kind is None:continue
            wrong=outputs.lpe_problem(cell.text()) if kind.currentData()=='lpe' or (kind.currentData()=='visibility' and cell.text().strip()) else None
            blocked=self.table.blockSignals(True)
            self.mark(cell,wrong);cell.setToolTip(wrong or '')
            self.table.blockSignals(blocked)
            if wrong and not first:first='%s: %s'%(self.table.item(row,0).text() if self.table.item(row,0) else 'Row %d'%(row+1),wrong)
        self.say(first,'wrong')
    def native_expressions(self):
        return [(row,self.table.item(row,2).text().strip()) for row in range(self.table.rowCount())
                if self.table.cellWidget(row,1).currentData()=='lpe'
                or (self.table.cellWidget(row,1).currentData()=='visibility' and self.table.item(row,2).text().strip())]
    def check_native(self):
        from pathlib import Path
        from . import native,lpe_validation
        try:
            expressions=self.native_expressions()
            if not expressions:raise ValueError('Add a light path output first')
            runtime=native.configured_runtime(QtCore.QSettings('MoonRayForModo',native.settings_name()))
            self._native_temp=QtCore.QTemporaryDir()
            if not self._native_temp.isValid():raise ValueError('Cannot create a temporary validation folder')
            directory=Path(self._native_temp.path());path=lpe_validation.prepare(directory,[v for _,v in expressions])
            process=QtCore.QProcess(self);terminal.watch(process,'MoonRay outputs');self._native_process=process;self._native_job=(expressions,directory)
            self._native_log=bytearray();self.native_button.setEnabled(False)
            process.setProcessChannelMode(QtCore.QProcess.MergedChannels)
            environment=QtCore.QProcessEnvironment()
            for key,value in native.environment(runtime).items():environment.insert(key,value)
            process.setProcessEnvironment(environment);process.setWorkingDirectory(str(directory))
            process.readyReadStandardOutput.connect(self.native_read)
            process.finished.connect(self.native_finished)
            process.errorOccurred.connect(self.native_error)
            process.setProgram(str(runtime/'moonray.exe'))
            process.setArguments(native.arguments(path,directory/'beauty.exr',threads=1,mode='scalar'))
            self.say('Checking expressions with MoonRay in a temporary one-pixel scene...')
            self._native_timer.start(60000);process.start()
        except Exception as exc:
            self.say(str(exc),'wrong');self.native_button.setEnabled(True)
    def native_read(self):
        if self._native_process:self._native_log.extend(self._native_process.readAllStandardOutput().data())
    def native_timeout(self):
        if self._native_process and self._native_job:
            self._native_process.kill()
            self.say('Native validation timed out; no result was accepted.','wrong')
    def native_error(self,error):
        if error==QtCore.QProcess.FailedToStart:self.native_finished(-1,QtCore.QProcess.CrashExit)
    def native_finished(self,code,status):
        if self._native_job is None:return
        from . import lpe_validation
        self.native_read();expressions,directory=self._native_job;self._native_job=None;self._native_timer.stop()
        self.native_button.setEnabled(True)
        try:
            if self._native_closing:return
            if self.native_expressions()!=expressions:
                self.say('Expressions changed during the check; run it again.');return
            failed=lpe_validation.results(directory,len(expressions),code,bytes(self._native_log).decode('utf-8',errors='replace'))
            blocked=self.table.blockSignals(True)
            for index,(row,expression) in enumerate(expressions):
                cell=self.table.item(row,2);wrong=failed.get(index)
                self.mark(cell,wrong);cell.setToolTip(wrong or 'Accepted by the MoonRay parser; matching scene paths are not verified')
            self.table.blockSignals(blocked)
            self.say('%d expression(s) rejected by MoonRay; hover over marked fields.'%len(failed) if failed else
                     'MoonRay accepted the expressions. This does not verify that matching light paths exist in your scene.','wrong' if failed else 'good')
        except Exception as exc:self.say(str(exc),'wrong')
        finally:
            self._native_temp.remove()
            if self._native_process:self._native_process.deleteLater();self._native_process=None
    def done(self,result):
        self._native_closing=True
        if self._native_process and self._native_process.state()!=QtCore.QProcess.NotRunning:
            self._native_process.kill();self._native_process.waitForFinished(1000)
        super().done(result)
    def light_group(self):
        label,ok=QtWidgets.QInputDialog.getText(self,'Light-group output','Light group label (set in Lighting scene controls)')
        if not ok:return
        import re
        if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*',label):QtWidgets.QMessageBox.warning(self,'Light group','Use letters, numbers and underscores.');return
        self.add({'name':label+'_light','kind':'lpe','expression':"C.*<L.'"+label+"'>"})
    def visibility(self):
        """A visibility output: how much light reaches each point, from every light or from one light group."""
        label,ok=QtWidgets.QInputDialog.getText(self,'Visibility output','Light group label (set in Lighting scene controls); leave empty for every light')
        if not ok:return
        import re
        label=label.strip()
        if label and not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*',label):QtWidgets.QMessageBox.warning(self,'Visibility','Use letters, numbers and underscores.');return
        self.add({'name':self.free((label+'_visibility') if label else 'visibility'),'kind':'visibility','expression':outputs.visibility_expression(label)})
    def add(self,v):
        row=self.table.rowCount();self.table.insertRow(row)
        for col,key in ((0,'name'),(2,'expression'),(5,'part')):self.table.setItem(row,col,QtWidgets.QTableWidgetItem(str(v.get(key,''))))
        for col,key,choices,default in ((1,'kind',[(label,key) for key,label in outputs.KINDS.items()],'lpe'),(3,'precision',[('32-bit float',0),('16-bit half',1)],0),(4,'filter',[(n,i) for i,n in enumerate(('Average','Sum','Minimum','Maximum','Consistent sampling','Closest'))],0)):
            widget=editor_style.roomy(QtWidgets.QComboBox())
            for label,value in choices:widget.addItem(label,value)
            widget.setCurrentIndex(max(0,widget.findData(v.get(key,default))));self.table.setCellWidget(row,col,widget)
        category=editor_style.roomy(QtWidgets.QComboBox())
        for key in ('object','material','asset'):category.addItem(key.title(),key)
        category.setCurrentIndex(max(0,category.findData(v.get('category','object'))));self.table.setCellWidget(row,7,category)
        depth=QtWidgets.QSpinBox();depth.setRange(1,16);depth.setValue(v.get('depth',6));self.table.setCellWidget(row,6,depth)
        self.table.cellWidget(row,1).currentIndexChanged.connect(lambda index:self.check())
        self.check()
    def accept(self):
        try:
            entries=[]
            for row in range(self.table.rowCount()):
                v={key:self.table.item(row,col).text().strip() for col,key in ((0,'name'),(2,'expression'),(5,'part'))}
                v.update({key:self.table.cellWidget(row,col).currentData() for col,key in ((1,'kind'),(3,'precision'),(4,'filter'))});v['depth']=self.table.cellWidget(row,6).value();v['category']=self.table.cellWidget(row,7).currentData();entries.append(v)
            self.entries=outputs.values(entries)
        except ValueError as exc:QtWidgets.QMessageBox.warning(self,'Render outputs',str(exc));return
        super().accept()
