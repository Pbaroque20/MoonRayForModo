# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Asynchronous RDL decoding followed by an undoable editable scene import."""
import json,re
from pathlib import Path
from PySide2 import QtCore,QtWidgets
from . import native,rdl_import
from . import terminal

def bytes_read(pid):
 """How many bytes a running process has read from files so far, or None where that cannot be asked."""
 try:
  import ctypes
  from ctypes import wintypes
  class Counters(ctypes.Structure):
   _fields_=[(name,ctypes.c_ulonglong) for name in ('read_count','write_count','other_count','read_bytes','written_bytes','other_bytes')]
  kernel=ctypes.WinDLL('kernel32',use_last_error=True)
  kernel.OpenProcess.restype=wintypes.HANDLE;kernel.OpenProcess.argtypes=[wintypes.DWORD,wintypes.BOOL,wintypes.DWORD]
  kernel.GetProcessIoCounters.argtypes=[wintypes.HANDLE,ctypes.POINTER(Counters)];kernel.CloseHandle.argtypes=[wintypes.HANDLE]
  handle=kernel.OpenProcess(0x1000,False,int(pid))
  if not handle:return None
  try:
   held=Counters()
   return int(held.read_bytes) if kernel.GetProcessIoCounters(handle,ctypes.byref(held)) else None
  finally:kernel.CloseHandle(handle)
 except Exception:return None

def clock(seconds):return '%d:%02d'%(int(seconds)//60,int(seconds)%60)
def megabytes(count):return '%s MB'%format(int(round(count/1048576.0)),',')

class Dialog(QtWidgets.QDialog):
 def __init__(self,parent=None):
  super().__init__(parent);self.setWindowTitle('Import MoonRay RDL as editable objects');self.resize(700,500)
  self.data=None;self.output=bytearray();self.errors='';self.path=None;self.auto=False
  layout=QtWidgets.QVBoxLayout(self)
  layout.addWidget(QtWidgets.QLabel('Bring a MoonRay scene into the current Modo scene, or a new one: meshes, instances and curves as Modo items, materials as MoonRay materials,\n'
   'and lights, light filters, volumes and other MoonRay objects as MoonRay items. What cannot be held is listed before anything is made.'))
  self.report=QtWidgets.QPlainTextEdit();self.report.setReadOnly(True);layout.addWidget(self.report,1)
  # How far the reading of the scene's files has come: a large scene takes minutes before there is anything to list.
  self.stage=QtWidgets.QLabel('');self.stage.setVisible(False);layout.addWidget(self.stage)
  self.bar=QtWidgets.QProgressBar();self.bar.setRange(0,1000);self.bar.setTextVisible(False);self.bar.setVisible(False);layout.addWidget(self.bar)
  self.ticker=QtCore.QTimer(self);self.ticker.setInterval(400);self.ticker.timeout.connect(self.tick)
  self.began=QtCore.QElapsedTimer();self.size=0;self.told=None;self.pending_error=''
  self.alone=QtWidgets.QCheckBox('Light it only as the RDL scene is lit');self.alone.setChecked(True)
  self.alone.setToolTip("Sets the lights already in the Modo scene not to render and keeps Modo's environment out of MoonRay's picture,\nso that the imported scene renders as it did. Off, the scene's lights are added to what is there.")
  layout.addWidget(self.alone)
  row=QtWidgets.QHBoxLayout();layout.addLayout(row)
  self.choose=QtWidgets.QPushButton('Choose RDL scene…');self.choose.clicked.connect(lambda:self.load());row.addWidget(self.choose)
  self.import_button=QtWidgets.QPushButton('Import editable objects');self.import_button.setEnabled(False);self.import_button.clicked.connect(lambda:self.apply());row.addWidget(self.import_button)
  self.import_button.setToolTip('Bring the scene into the Modo scene that is open')
  # Into a scene of its own, so that what is open is left as it is.
  self.new_button=QtWidgets.QPushButton('Import into a new scene');self.new_button.setEnabled(False);self.new_button.clicked.connect(lambda:self.apply(True));row.addWidget(self.new_button)
  self.new_button.setToolTip('Make a new Modo scene and bring the MoonRay scene into that; the scene that is open is left as it is')
  self.cancel=QtWidgets.QPushButton('Cancel loading');self.cancel.setEnabled(False);self.cancel.clicked.connect(self.abort);row.addWidget(self.cancel)
  self.close_button=QtWidgets.QPushButton('Close');self.close_button.clicked.connect(self.close);row.addWidget(self.close_button)
  self.process=QtCore.QProcess(self);terminal.watch(self.process,'RDL reader');self.process.readyReadStandardOutput.connect(self.read);self.process.readyReadStandardError.connect(self.read_error)
  self.process.finished.connect(self.finished);self.process.errorOccurred.connect(self.error)
 def ready(self,on):
  """Whether there is a scene read and waiting to be brought in: both ways of bringing it in are offered, or neither."""
  self.import_button.setEnabled(bool(on));self.new_button.setEnabled(bool(on))
 def load(self,path=None):
  if self.process.state()!=QtCore.QProcess.NotRunning:return
  if not path:path,_=QtWidgets.QFileDialog.getOpenFileName(self,'Choose MoonRay scene','','MoonRay scenes (*.rdla *.rdlb *.rdl)')
  if not path:return
  try:
   self.path=Path(path).resolve()
   if not self.path.is_file() or self.path.suffix.lower() not in ('.rdla','.rdlb','.rdl'):raise ValueError('Choose an existing RDL scene')
   if self.path.suffix.lower()=='.rdl':raise ValueError('Use .rdla for an ASCII MoonRay scene or .rdlb for a binary MoonRay scene; generic .rdl is ambiguous.')
   settings=QtCore.QSettings('MoonRayForModo',native.settings_name());runtime=native.configured_runtime(settings)
   helper=runtime/'modo_rdl_import.exe'
   if not helper.is_file():raise ValueError('Install the RDL-import runtime before importing')
   self.data=None;self.output.clear();self.errors='';self.told=None;self.pending_error='';self.ready(False);self.choose.setEnabled(False);self.cancel.setEnabled(True)
   env=QtCore.QProcessEnvironment()
   for key,value in native.environment(runtime).items():env.insert(key,value)
   self.process.setProcessEnvironment(env);self.process.setWorkingDirectory(str(self.path.parent));self.process.setProgram(str(helper));together=rdl_import.files(self.path);self.process.setArguments([together[0],str(runtime)]+together[1:])
   self.report.setPlainText('Reading '+' and '.join(Path(p).name for p in together)+' in '+str(self.path.parent)+'…');self.process.start()
   self.size=sum(Path(p).stat().st_size for p in together);self.began.start();self.bar.setRange(0,1000);self.bar.setValue(0)
   self.stage.setText('Opening the scene\'s files (%s)'%megabytes(self.size));self.stage.setVisible(True);self.bar.setVisible(True);self.ticker.start()
  except Exception as exc:self.report.setPlainText(str(exc));self.choose.setEnabled(True);self.cancel.setEnabled(False)
 def tick(self):
  """Say what the reader is doing: opening the files, by how much of them it has read; then handing the scene over."""
  if self.process.state()==QtCore.QProcess.NotRunning:return
  spent=clock(self.began.elapsed()/1000.0)
  kind,done,whole=self.told or ('',0,0)
  if self.output:
   if kind=='sending' and done:
    self.bar.setRange(0,1000);self.bar.setValue(int(1000*min(1.0,len(self.output)/done)))
    self.stage.setText('Receiving the scene: %s of %s (%s)'%(megabytes(len(self.output)),megabytes(done),spent));return
   self.bar.setRange(0,0);self.stage.setText('Receiving the scene: %s so far (%s)'%(megabytes(len(self.output)),spent));return
  if kind=='objects' and whole:
   self.bar.setRange(0,1000);self.bar.setValue(int(1000*done/whole))
   self.stage.setText('Describing the scene: %s of %s objects (%s)'%(format(done,','),format(whole,','),spent));return
  if kind in ('writing','sending'):
   self.bar.setRange(0,0);self.stage.setText('Writing the scene out to hand over (%s)'%spent);return
  read=bytes_read(self.process.processId())
  if read is None or not self.size:
   self.bar.setRange(0,0);self.stage.setText('Opening the scene\'s files (%s, %s)'%(megabytes(self.size),spent));return
  if read>=self.size:
   self.bar.setRange(0,0);self.stage.setText('Files read; MoonRay is making the scene of them (%s)'%spent);return
  self.bar.setRange(0,1000);self.bar.setValue(int(1000*read/self.size))
  self.stage.setText('Opening the scene\'s files: %s of %s (%s)'%(megabytes(read),megabytes(self.size),spent))
 def settle(self):
  self.ticker.stop();self.stage.setVisible(False);self.bar.setVisible(False)
 def read(self):
  self.output.extend(self.process.readAllStandardOutput().data())
  # As text a scene is three to four times the size of its binary file; a scene of a few hundred megabytes fits.
  if len(self.output)>2048*1024*1024:self.abort();self.report.setPlainText('Scene exceeds the import transfer limit (2 GiB as text).')
 def read_error(self):
  text=self.pending_error+self.process.readAllStandardError().data().decode('utf-8',errors='replace')
  lines=text.split('\n');self.pending_error=lines.pop()
  for line in lines:
   # The reader's own word of how far it has come is kept apart from what it says went wrong.
   found=re.match(r'@@MODO_RDL_STAGE (\w+) (\d+) (\d+)',line.strip())
   if found:self.told=(found.group(1),int(found.group(2)),int(found.group(3)))
   else:self.errors=(self.errors+line+'\n')[-16384:]
 def error(self,value):
  if value==QtCore.QProcess.FailedToStart:self.settle();self.report.setPlainText(self.process.errorString());self.choose.setEnabled(True);self.cancel.setEnabled(False)
 def finished(self,code,status):
  self.read();self.read_error();self.errors+=self.pending_error;self.pending_error='';self.choose.setEnabled(True);self.cancel.setEnabled(False)
  self.ticker.stop()
  if not code and status==QtCore.QProcess.NormalExit:
   # Working out what the scene holds stops Modo from answering for a while; say so before it starts.
   self.bar.setRange(0,0);self.stage.setText('Working out what to import from %s of scene…'%megabytes(len(self.output)));QtWidgets.QApplication.processEvents()
  try:
   if code or status!=QtCore.QProcess.NormalExit:raise ValueError(self.errors or 'RDL loading canceled or failed')
   marker=b'@@MODO_RDL_JSON';offset=self.output.rfind(marker)
   if offset<0:raise ValueError('Decoder returned no scene document')
   document=json.loads(bytes(self.output[offset+len(marker):]).decode('utf-8'));self.output.clear()
   self.data=rdl_import.plan(document,self.path)
   counts=rdl_import.summary(self.data);counts=counts[:1].upper()+counts[1:]+' ready.'
   self.report.setPlainText(counts+'\n\n'+'\n'.join(self.data['warnings']))
   self.ready(not rdl_import.empty(self.data))
   # Opened from File > Open: the scene was asked for, so it is brought in without a second asking.
   if self.auto and not rdl_import.empty(self.data):QtCore.QTimer.singleShot(0,self.apply)
   self.auto=False
  except Exception as exc:
   message=str(exc)
   missing=re.search(r"global variable '([^']+)' was never declared",message)
   if missing and 'DSO' in message:
    message=('The scene requires '+missing.group(1)+', which could not be loaded from the selected MoonRay runtime. '
     'Choose the updated bundled runtime in MoonRay settings. Third-party geometry or shader plugins require a compatible Windows build.\n\n'+message)
   self.report.setPlainText('Cannot import: '+message)
  finally:self.settle()
 def apply(self,new=False):
  if self.data is None:return
  try:
   import lx
   # A scene of its own first: what is brought in then goes into that, and the scene that was open is untouched.
   if new:lx.eval('scene.new')
   # Building heavy meshes takes a while, and Modo cannot answer meanwhile: say how far it has come, and let it be stopped.
   total=sum(len(m['faces']) for m in self.data['meshes'])
   bar=QtWidgets.QProgressDialog('Importing…','Stop',0,1000,self) if total>50000 else None
   if bar:bar.setWindowTitle('Import MoonRay scene');bar.setWindowModality(QtCore.Qt.WindowModal);bar.setMinimumDuration(0);bar.setValue(0)
   def progress(done,whole,what):
    if not bar:return True
    bar.setLabelText('Building %s\n%s of %s polygons'%(what,format(done,','),format(whole,',')));bar.setValue(int(1000*done/max(1,whole)))
    QtWidgets.QApplication.processEvents()
    return not bar.wasCanceled()
   rdl_import.pending=dict(self.data,alone=self.alone.isChecked(),progress=progress)
   try:lx.eval('moonray.rdl.apply')
   finally:
    if bar:bar.close()
   self.report.setPlainText(rdl_import.result);self.ready(False)
  except Exception as exc:
   stopped=isinstance(exc,rdl_import.Cancelled) or 'Cancelled' in str(exc)
   self.report.setPlainText('Import stopped. What it had made was taken back; nothing in the scene has changed.' if stopped else 'Import failed: '+str(exc))
  finally:rdl_import.pending=None
 def abort(self):
  if self.process.state()!=QtCore.QProcess.NotRunning:self.process.kill()
 def closeEvent(self,event):self.abort();super().closeEvent(event)

_dialog=None
def show(path=None,auto=False):
 """Open the importer's window; with a path, begin reading that scene, and with auto, import it once it is read."""
 global _dialog
 if _dialog is None:_dialog=Dialog()
 _dialog.show();_dialog.raise_();_dialog.activateWindow()
 if path:_dialog.auto=bool(auto);_dialog.load(path)
