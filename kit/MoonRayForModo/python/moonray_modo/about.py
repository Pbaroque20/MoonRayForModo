# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Plugin About window with user-supplied artwork and separate license credits, and the check of the installed files."""
import threading
from pathlib import Path
from PySide2 import QtCore,QtGui,QtWidgets
from . import editor_style, __version__, build_number, MOONRAY_RELEASE, MOONRAY_VERSION


def _to_recycle_bin(path):
    """Whether a file could be moved there: not while it is in use, nor from a drive that has none."""
    return bool(QtCore.QFile(str(path)).moveToTrash())


def check_files(parent=None):
    """Every file of the installed kit compared with the lists it came with (install_audit), on a thread of its own, in a window that
    says how far it is and then what is stale, missing or left over, and moves what older versions left behind to the Recycle Bin
    when told to; closed, it leaves off."""
    from . import install_audit
    from .preferences import Preferences
    chosen=Preferences().get('runtime')
    dialog=editor_style.window(QtWidgets.QDialog(parent),'Check Installed Files',(640,360))
    form,foot=editor_style.laid(dialog)
    words=editor_style.log('Comparing every file of the installed kit with the list it came with. This can take a minute or two.')
    bar=QtWidgets.QProgressBar();bar.setRange(0,0);bar.setTextVisible(False)
    copy=QtWidgets.QPushButton('Copy');copy.setToolTip('Copies what was found, to paste it into a message or a report.')
    copy.clicked.connect(lambda checked=False:QtWidgets.QApplication.clipboard().setText(words.toPlainText()))
    folder=QtWidgets.QPushButton('Open Kit Folder');folder.setToolTip('Shows the folder the kit is installed in.')
    folder.clicked.connect(lambda checked=False:QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(install_audit.kit_root()))))
    remove=QtWidgets.QPushButton('Remove Leftovers...');remove.setVisible(False)
    remove.setToolTip('Moves what older versions of the kit left behind to the Recycle Bin. A file that is in no list may be your own, and is left alone.')
    close=QtWidgets.QPushButton('Close');close.clicked.connect(dialog.accept)
    # (Enter closes the window and does nothing else.)
    for button in (remove,copy,folder):button.setAutoDefault(False)
    close.setDefault(True)
    form.addWidget(words,1);form.addWidget(bar)
    for button in (remove,copy,folder):foot.addWidget(button)
    foot.addStretch(1);foot.addWidget(close)
    state={'done':0,'all':0,'said':None,'left':False,'found':None}
    def each(done,count):state.update(done=done,all=count)
    def look():
        def audit():return install_audit.audit(chosen=chosen,each=each,stop=lambda:state['left'])
        try:
            found=audit()
            if found is not None and install_audit.mend(install_audit.kit_root(),chosen,found):found=audit()
            if state['left']:return
            install_audit.remember(found,chosen=chosen)
            state.update(found=found,said=install_audit.told(found))
        except Exception as exc:state['said']='The files could not be compared: %s'%exc
    def follow():
        if state['all']:bar.setRange(0,state['all']);bar.setValue(state['done'])
        if state['said'] is not None:
            timer.stop();bar.setRange(0,1);bar.setValue(1);words.setPlainText(state['said'])
            remove.setVisible(bool(install_audit.leftovers(state['found'])))
    def clear():
        try:
            gone,kept=install_audit.clear(install_audit.kit_root(),state['found'],_to_recycle_bin,each)
            install_audit.remember(state['found'],chosen=chosen)
            state['said']=install_audit.cleared(gone,kept)+'\n\n'+install_audit.told(state['found'])
        except Exception as exc:state['said']='The leftovers could not be removed: %s'%exc
    def ask(checked=False):
        count=len(install_audit.leftovers(state['found']))
        if QtWidgets.QMessageBox.question(dialog,'Remove Leftovers','Move the %s that older versions of the kit left behind to the Recycle Bin?\n\n'
                'This version does not use %s. Files of your own are left alone.'%('file' if count==1 else '%s files'%format(count,','),'it' if count==1 else 'them'),
                QtWidgets.QMessageBox.Yes|QtWidgets.QMessageBox.Cancel)!=QtWidgets.QMessageBox.Yes:return
        remove.setVisible(False);state.update(done=0,all=0,said=None);bar.setRange(0,0);timer.start(100)
        threading.Thread(target=clear,name='MoonRay leftovers',daemon=True).start()
    remove.clicked.connect(ask)
    timer=QtCore.QTimer(dialog);timer.timeout.connect(follow);timer.start(100)
    threading.Thread(target=look,name='MoonRay installed files',daemon=True).start()
    dialog.exec_()
    state['left']=True


def show(parent=None):
    root=Path(__file__).resolve().parents[2]
    dialog=editor_style.window(QtWidgets.QDialog(parent),'About MoonRay for Modo',(760,590))
    layout,row=editor_style.laid(dialog,(0,0,0,0),0)
    artwork=QtWidgets.QLabel();artwork.setAlignment(QtCore.Qt.AlignCenter);artwork.setStyleSheet('background:black;')
    pixmap=QtGui.QPixmap(str(root/'assets/about-moonray.png'))
    if not pixmap.isNull():
        artwork.setPixmap(pixmap.scaledToWidth(760,QtCore.Qt.SmoothTransformation))
        # The picture keeps its own height, so that a taller window goes to the credits below it.
        artwork.setFixedHeight(artwork.pixmap().height())
    layout.addWidget(artwork)
    named=QtWidgets.QLabel('MoonRay for Modo');named.setObjectName('title');named.setStyleSheet('font-size:15px;padding:16px 20px 2px 18px;');layout.addWidget(named)
    credits=QtWidgets.QLabel('Developed by Raphael Tobar w/ AI-Assistance\nVersion '+__version__+' · Build '+build_number()+' — Pre-production release\n\nApache License 2.0 · Copyright © 2026 Raphael Tobar\nMoonRay renderer: OpenMoonRay '+MOONRAY_RELEASE+' (MoonRay '+MOONRAY_VERSION+'), compiled for Windows\nMoonRay license: Apache License 2.0 · DreamWorks Animation / OpenMoonRay\nMoonLightIPR GPU preview: created by Raphael Tobar · Apache License 2.0 · not affiliated with DreamWorks Animation\nXPU2: Asynchronous Monte Carlo Path Tracer designed by Raphael Tobar · Apache License 2.0 · not affiliated with or endorsed by DreamWorks Animation\nXPU2 Rhea: Surface Radiance Cache Projector designed by Raphael Tobar · Apache License 2.0 · not affiliated with or endorsed by DreamWorks Animation\nRhizome: Decentralized Rendering designed by Raphael Tobar · Apache License 2.0 · not affiliated with or endorsed by DreamWorks Animation\nModo 16.1v9 · Windows x64 · CPU / AVX + NVIDIA XPU and XPU2 · 32 GB of RAM recommended for XPU2\n\nIndependent integration. MaterialX translation is a supported subset.\nRendering and compatibility validation are ongoing.')
    credits.setWordWrap(True);credits.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
    credits.setStyleSheet('padding:0px 20px 18px 20px;')
    # A wrapped label does not tell the layout how tall its lines make it: without this its last lines were cut off
    # once a credit wrapped.
    credits.ensurePolished();credits.setMinimumHeight(credits.heightForWidth(760))
    layout.addWidget(credits)
    layout.addStretch(1)
    def license_text(filename,title):
        child=editor_style.window(QtWidgets.QDialog(dialog),title,(680,500))
        form,foot=editor_style.laid(child);form.addWidget(editor_style.log((root/filename).read_text(encoding='utf-8')))
        editor_style.closing(child,foot);child.exec_()
    for title,filename in [('License','LICENSE.txt'),('Third-party notices','THIRD_PARTY.txt')]:
        button=QtWidgets.QPushButton(title);button.clicked.connect(lambda checked=False,f=filename,t=title:license_text(f,t));row.addWidget(button)
    check=QtWidgets.QPushButton('Check Installed Files...');check.setToolTip('Compares every file of the kit with its release and names those that are stale, missing or left over from an older version.')
    check.clicked.connect(lambda checked=False:check_files(dialog));row.addWidget(check)
    editor_style.closing(dialog,row)
    dialog.exec_()
