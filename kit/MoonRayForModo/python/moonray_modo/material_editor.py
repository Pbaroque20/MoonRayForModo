# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Schema-driven native MoonRay material editor; invoked inside an undoable command."""
import json
from PySide2 import QtWidgets
from . import editor_style, shader_library, properties


# The attribute a material's one colour in the assignment dialog goes to, the first of these the material has.
COLOURS=('albedo','color','metallic_color','diffuse_color','transmission_color','emission')


def colour_attribute(shader):
    """Which attribute of a MoonRay material holds its main colour, or None if it has none of the usual ones."""
    attributes=shader_library.catalog().get(shader,{}).get('attributes',{})
    return next((key for key in COLOURS if attributes.get(key,{}).get('type')=='Rgb'),None)


def linear(value):
    """A colour picked on screen as the number the renderer works with."""
    return value/12.92 if value<=.04045 else ((value+.055)/1.055)**2.4


def on_screen(value):
    """A colour the renderer works with as it is shown on screen (linear's inverse)."""
    value=max(0.0,min(1.0,float(value)))
    return value*12.92 if value<=.0031308 else 1.055*value**(1/2.4)-.055


def choose(target='',taken=(),look=None):
    """Ask what material to assign, as Modo's own Polygon Set Material does: a name, the kind of MoonRay material, a
    colour, and how its polygons are smoothed. Returns {'shader','name','replace','color','smoothing','angle'}, or False
    if the user backs out; replace: the user chose to replace the material of that name. target says in words what the
    material is going on; taken are names already in use, offered in the name's list.

    look(name) says what an existing material of that name is ({'shader','color'}, materials.existing_look), None where
    there is none. Naming one shows its colour, and Assign Material to Selected puts it on the selection as it
    is, as Modo's Polygon Set Material does with an existing name: then {'existing': name} is returned."""
    from PySide2 import QtGui
    names=sorted(shader_library.catalog())
    dialog=editor_style.window(QtWidgets.QDialog(),'Assign MoonRay Material')
    body,foot=editor_style.laid(dialog)
    from .materials import serial_name
    # A material's group is named after its kind (DwaBaseMaterial), numbered only once that is taken: DwaBaseMaterial (2),
    # Brick (2)... (the user, 2026-12-03).
    def unused(wanted,numbered=False):
        return serial_name(wanted,taken,numbered)
    # What the dialog starts with is set on the MoonRay page of Modo's Preferences.
    from .preferences import Preferences
    usual=Preferences()
    first=usual.get('assign/shader') if usual.get('assign/shader') in names else 'DwaBaseMaterial'
    kind=editor_style.roomy(QtWidgets.QComboBox());kind.addItems(names);kind.setCurrentText(first)
    # The name: typed, or picked from the materials the scene already has (Modo's own M lists them too).
    names_list=editor_style.roomy(QtWidgets.QComboBox());names_list.setEditable(True);names_list.setInsertPolicy(QtWidgets.QComboBox.NoInsert)
    names_list.addItems(sorted((n for n in taken if n),key=str.casefold))
    names_list.setToolTip('A new name, or one the scene already has: you are asked before a material of that name is overridden.')
    name=names_list.lineEdit();name.setText(unused(first));name.selectAll()
    # The name follows the kind until the user types or picks one of their own.
    own=[False]
    name.textEdited.connect(lambda text:own.__setitem__(0,True))
    names_list.activated.connect(lambda index:own.__setitem__(0,True))
    picked=[QtGui.QColor(204,204,204)]
    swatch=QtWidgets.QPushButton();swatch.setFixedHeight(22);swatch.setAutoDefault(False)
    def show():
        swatch.setStyleSheet(editor_style.swatch(picked[0].name()))
    def pick():
        # The kit's own colour picker, as in MoonShine and the Compositor.
        from . import colour_popup
        def changed(rgb):picked[0]=QtGui.QColor.fromRgbF(*(max(0.0,min(1.0,c)) for c in rgb));show()
        colour_popup.pick((picked[0].redF(),picked[0].greenF(),picked[0].blueF()),dialog,swatch,changed,'Material colour')
    swatch.clicked.connect(pick);show()
    def kind_changed(text):
        if not own[0]:name.setText(unused(text))
        has=colour_attribute(text) is not None
        swatch.setEnabled(has);swatch.setToolTip('' if has else 'This kind of material has no single colour to set here.')
    kind.currentTextChanged.connect(kind_changed)
    smoothing=QtWidgets.QCheckBox('Smooth across edges');smoothing.setChecked(usual.get('assign/smooth'))
    smoothing.setToolTip('Off, every polygon of this material is flat. On, neighbouring polygons are smoothed together\nwhere the angle between them is within the angle below.')
    angle=QtWidgets.QDoubleSpinBox();angle.setRange(0.0,180.0);angle.setDecimals(1);angle.setSuffix(' \u00b0');angle.setValue(usual.get('assign/angle'))
    angle.setToolTip('Edges sharper than this stay sharp. 40 is what Modo gives a new material; 180 smooths everything,\nwhich is what MoonRay does when it is left to itself.')
    follow=QtWidgets.QCheckBox('Let this material say how its polygons are smoothed');follow.setChecked(True)
    follow.setToolTip('Off, the mesh is smoothed as before: everywhere, or as its MoonRay object overrides say.')
    def follow_changed(on):
        smoothing.setEnabled(on);angle.setEnabled(on and smoothing.isChecked())
    follow.toggled.connect(follow_changed);smoothing.toggled.connect(lambda on:angle.setEnabled(on and follow.isChecked()))
    # An existing material named: its own colour is shown (it was the dialog's starting grey, whatever the material), and
    # Assign Material to Selected is offered.
    known=[None]
    def named(text):
        found=look(text.strip()) if look and text.strip() else None
        known[0]=text.strip() if found is not None else None
        assign.setEnabled(found is not None)
        if found is None:return
        if found.get('color'):
            picked[0]=QtGui.QColor.fromRgbF(*(on_screen(c) for c in found['color'][:3]));show()
    if target:body.addWidget(editor_style.words('Goes on '+target+'.'))
    form=editor_style.form(body)
    form.addRow('Name',names_list);form.addRow('Type',kind);form.addRow('Color',swatch)
    form.addRow('',follow);form.addRow('',smoothing);form.addRow('Smoothing angle',angle)
    body.addStretch(1)
    buttons=editor_style.answers(dialog,foot,accept=lambda:accept())
    assign=buttons.addButton('Assign Material to Selected',QtWidgets.QDialogButtonBox.ActionRole)
    assign.setToolTip('Put the existing material of this name on the selection, as it is: nothing new is made.\n'
                      'Available when the name is a material the scene already has.')
    assign.setEnabled(False)
    chosen=[None,False]
    existing=[None]
    def assign_existing():
        if known[0] is None:return
        existing[0]=known[0];dialog.accept()
    assign.clicked.connect(assign_existing)
    names_list.editTextChanged.connect(named)
    named(name.text())
    def accept():
        # A name already in use: the user chooses. Replace puts this material in place of that one, on its polygons and
        # meshes and on these; or it takes the next free name of that series (Brick, Brick (2), Brick (3)...); or Cancel
        # goes back to the dialog.
        wanted=name.text().strip() or unused(kind.currentText())
        replace=False
        if wanted in taken:
            free=unused(wanted)
            ask=QtWidgets.QMessageBox(QtWidgets.QMessageBox.Warning,'Material name in use',
                                      'A material named "%s" already exists.\n\n'
                                      'Replace: this material takes its place, on the polygons and meshes that have it '
                                      'and on these.\nOr make a new material named "%s".'%(wanted,free),parent=dialog)
            replacing=ask.addButton('Replace "%s"'%wanted,QtWidgets.QMessageBox.DestructiveRole)
            create=ask.addButton('Create "%s"'%free,QtWidgets.QMessageBox.AcceptRole)
            ask.addButton(QtWidgets.QMessageBox.Cancel)
            ask.setDefaultButton(create)
            ask.exec_()
            if ask.clickedButton() is replacing:
                replace=True
            elif ask.clickedButton() is create:
                wanted=free
            else:
                name.setFocus();name.selectAll();return
        chosen[0],chosen[1]=wanted,replace;dialog.accept()
    name.setFocus()
    if dialog.exec_()!=QtWidgets.QDialog.Accepted:return False
    if existing[0] is not None:return {'existing':existing[0]}
    shader=kind.currentText()
    return {'shader':shader,'name':chosen[0] or unused(shader),'replace':chosen[1],
            'color':[linear(picked[0].redF()),linear(picked[0].greenF()),linear(picked[0].blueF())] if colour_attribute(shader) else None,
            'smoothing':(smoothing.isChecked() if follow.isChecked() else None),'angle':angle.value()}


def edit(item, scene):
    settings=properties.read(item)
    dialog=editor_style.window(QtWidgets.QDialog(),'MoonShine Material — '+item.name,(760,680))
    layout,foot=editor_style.laid(dialog)
    types=editor_style.roomy(QtWidgets.QComboBox())
    types.addItems(sorted(shader_library.catalog()))
    types.setCurrentText(settings.get('native_shader') or 'DwaBaseMaterial')
    chosen=editor_style.form(layout);chosen.addRow('MoonRay material override',types)
    info=editor_style.words('Saving selects a native MoonRay material override for this Shader Tree material. Its native properties replace the translated Modo surface controls; compatible image layers still bind. Choose Modo controls in the main material dropdown to return to Modo shading.\nHair materials require strands; use the node editor for connected inputs.')
    layout.addWidget(info)
    search=QtWidgets.QLineEdit();search.setPlaceholderText('Filter parameters');layout.addWidget(search)
    scroll=QtWidgets.QScrollArea();scroll.setWidgetResizable(True);layout.addWidget(scroll)
    editors={}; rows=[]; drafts={settings.get('native_shader') or 'DwaBaseMaterial':settings.get('native_parameters',{})}
    current=[None]
    def values():
        result={}
        for key,(widget,spec) in editors.items():
            if isinstance(widget,QtWidgets.QComboBox):
                value=widget.currentData()
                if value is None: continue
            else:
                text=widget.text().strip()
                if not text: continue
                if spec['type']=='String': value=text
                else:
                    try: value=json.loads(text)
                    except ValueError: raise ValueError(key+': enter a number or JSON array such as [1, 0.5, 0]')
            result[key]=value
        return shader_library.validate(current[0],result)
    def filter_rows(*args):
        text=search.text().lower()
        for label,widget in rows:
            visible=text in label.text().lower() or text in widget.toolTip().lower()
            label.setVisible(visible);widget.setVisible(visible)
    def populate(name):
        if current[0]:
            try: drafts[current[0]]=values()
            except ValueError as exc:
                QtWidgets.QMessageBox.warning(dialog,'Invalid parameter',str(exc))
                types.blockSignals(True);types.setCurrentText(current[0]);types.blockSignals(False);return
        current[0]=name;editors.clear();rows.clear()
        container=QtWidgets.QWidget();container.setObjectName('page');form=editor_style.form();container.setLayout(form);form.setContentsMargins(0,0,6,0)
        params=drafts.get(name,{})
        for key,spec in sorted(shader_library.catalog()[name]['attributes'].items(),key=lambda kv:(kv[1].get('group',''),kv[0])):
            kind=spec['type'];value=params.get(key)
            if kind in ('Bool','SceneObject*') or 'enum' in spec:
                widget=editor_style.roomy(QtWidgets.QComboBox());widget.addItem('Default: '+str(spec.get('default','')),None)
                if kind=='Bool':
                    widget.addItem('Off',False);widget.addItem('On',True)
                elif kind=='SceneObject*':
                    interface=spec.get('interface','')
                    for candidate in scene.items('advancedMaterial',superType=True):
                        shader=properties.read(candidate).get('native_shader')
                        if candidate.id!=item.id and shader and shader_library.compatible(shader,interface):
                            widget.addItem(candidate.name,{'material':candidate.id})
                    if widget.count()==1: widget.setToolTip('No compatible native material inputs. Create an input material first.')
                else:
                    for label,number in spec['enum'].items(): widget.addItem(label,int(number))
                if value is not None:
                    match=next((i for i in range(widget.count()) if widget.itemData(i)==value),-1)
                    if match<0: widget.addItem('Missing reference (repair before rendering)',value);match=widget.count()-1
                    widget.setCurrentIndex(match)
            else:
                widget=QtWidgets.QLineEdit()
                widget.setPlaceholderText('Default: '+str(spec.get('default','')))
                if value is not None: widget.setText(value if kind=='String' else json.dumps(value))
            widget.setToolTip(widget.toolTip()+'\n'+str(spec.get('comment',''))+'\nType: '+kind)
            label=QtWidgets.QLabel(str(spec.get('group',''))+' / '+key)
            form.addRow(label,widget);editors[key]=(widget,spec);rows.append((label,widget))
        old=scroll.takeWidget()
        if old: old.deleteLater()
        scroll.setWidget(container);filter_rows()
    types.currentTextChanged.connect(populate);search.textChanged.connect(filter_rows)
    def save():
        try:
            params=values()
            library={candidate.id:properties.read(candidate) for candidate in scene.items('advancedMaterial',superType=True)}
            native=dict(settings,moonshine_override=True,native_shader=current[0],native_parameters=params,shader='DwaBaseMaterial')
            graph=native.get('node_graph')
            if graph:
                if graph['nodes'][graph['root']]['type']!=current[0]: native.pop('node_graph',None)
                else:
                    import copy
                    graph=copy.deepcopy(graph);root=graph['nodes'][graph['root']]
                    old=root.get('parameters',{})
                    for key in set(old)|set(params):
                        if old.get(key)!=params.get(key): root.setdefault('inputs',{}).pop(key,None)
                    root['parameters']=params;native['node_graph']=graph
            library[item.id]=native
            shader_library.attach_dependencies({'selected':dict(native)},library)
            properties.write(item,native)
            dialog.accept()
        except (ValueError,KeyError) as exc: QtWidgets.QMessageBox.warning(dialog,'Invalid material',str(exc))
    def preview_draft():
        import copy
        native=copy.deepcopy(settings)
        native.update(native_shader=current[0],native_parameters=values(),shader='DwaBaseMaterial')
        graph=native.get('node_graph')
        if graph:
            root=graph['nodes'][graph['root']]
            if root['type']!=current[0]:native.pop('node_graph',None)
            else:
                old=root.get('parameters',{});params=native['native_parameters']
                for key in set(old)|set(params):
                    if old.get(key)!=params.get(key):root.setdefault('inputs',{}).pop(key,None)
                root['parameters']=params
        return native
    def preview_widget():
        from .material_preview import show
        show(item,preview_draft,dialog)
    preview=QtWidgets.QPushButton('Preview on MoonRay Widget')
    preview.clicked.connect(preview_widget);foot.addWidget(preview)
    dialog.finished.connect(lambda *_:getattr(dialog,'_widget_preview',None) and dialog._widget_preview.close())
    editor_style.answers(dialog,foot,'Save',save)
    populate(types.currentText());dialog.exec_()
