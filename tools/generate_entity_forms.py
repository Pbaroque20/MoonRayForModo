# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Generate the MoonRay menu entries and property forms for MoonRay's own scene objects.

Reads entity_catalog.json and writes kit/MoonRayForModo/entities.cfg: the "Add MoonRay Item"
submenu that layout.cfg places in the MoonRay menu, and one form per class that shows in the item
properties when an item of that class is selected. The item types and their channels are those
lxserv/moonray_entities.py registers, both taken from entities.channels.
"""
import json
import sys
from pathlib import Path
import xml.etree.ElementTree as ET

root = Path(__file__).resolve().parents[1]
kit = root / 'kit/MoonRayForModo'
catalog = json.loads((kit / 'python/moonray_modo/entity_catalog.json').read_text(encoding='utf-8'))
sys.path.insert(0, str(kit / 'python'))
from moonray_modo import atmosphere_presets, entities, vintage_presets
config = ET.Element('configuration')
attributes = ET.SubElement(config, 'atom', type='Attributes')


def atom(parent, kind, text):
    ET.SubElement(parent, 'atom', type=kind).text = str(text)


def plain(text):
    """Modo's menus and forms showed stray characters for anything outside ASCII."""
    for odd, usual in (('\u2026', '...'), ('\u2014', '-'), ('\u2013', '-'), ('\u2018', "'"), ('\u2019', "'"), ('\u201c', '"'), ('\u201d', '"')):
        text = text.replace(odd, usual)
    return text.encode('ascii', 'ignore').decode('ascii')


def starred(text):
    """A tooltip's text with the asterisk of the proposed classes it names (entities.PROPOSED)."""
    import re
    names = '|'.join(re.escape(entities.display(name)) for name in entities.PROPOSED)
    return re.sub(r'(?<![*\w])(%s)\b' % names, r'*\1', text)


def control(parent, command, label, tip=''):
    item = ET.SubElement(parent, 'list', type='Control', val='cmd ' + command)
    atom(item, 'Label', plain(label))
    if tip:
        atom(item, 'Tooltip', starred(plain(tip)))


TIP_LENGTH = 90
# Attributes whose MoonRay name says little on its own: what the form calls them, and where it puts them.
REWORDED = {'label': {'label': 'AOV label', 'group': 'Advanced',
                      'comment': 'Optional name for picking this out in render passes (AOVs). Leave blank if you do not use it'},
            # MoonRay works these out and throws them away (createRayImpl discards sampleLens's weight).
            'bokeh_weight_location': {'label': 'bokeh weight location (no effect)',
                                      'comment': 'MoonRay does not use this yet, so changing it changes nothing'},
            # MoonRay's own comment calls it the focus distance; it is an f-stop (PerspectiveCamera.cc).
            'dof_aperture': {'label': 'dof aperture (f-stop)', 'comment': 'The f-stop: a lower number gives a shallower depth of field'},
            'bokeh_weight_strength': {'label': 'bokeh weight strength (no effect)',
                                      'comment': 'MoonRay does not use this yet, so changing it changes nothing'}}


def brief(comment):
    """MoonRay's description cut down to a tooltip someone will read: its first sentence, kept short."""
    import re
    text = ' '.join(str(comment).split())
    # The first sentence; a full stop inside a number or an abbreviation does not end it.
    found = re.match(r'(.+?[.!?])(?=\s+[A-Z(]|$)', text)
    text = (found.group(1) if found else text).rstrip('.')
    text = re.sub(r'\s*\((?:[^()]*)\)$', '', text)
    if len(text) > TIP_LENGTH:
        text = text[:TIP_LENGTH + 1].rsplit(' ', 1)[0].rstrip(',;:') + '...'
    return text


def spaced(name):
    """EnvLight -> Env Light; CookieLightFilter_v2 -> Cookie Light Filter v2."""
    if name == 'DomeMaster3DCamera':
        return 'Dome Master 3D Camera'
    words, current = [], ''
    for c in name.replace('_', ' '):
        if c.isupper() and current and not current[-1].isupper() and current[-1] != ' ':
            words.append(current)
            current = ''
        current += c
    return ' '.join((' '.join(words + [current])).split())


def sheet(key, label):
    result = ET.SubElement(attributes, 'hash', type='Sheet', key=key)
    atom(result, 'Label', label)
    atom(result, 'Layout', 'properties')
    return result


def nested(parent, key, label, collapsed=0, menu=False):
    """Modo defines a sub-sheet on its own and places it with a control that names it."""
    place = ET.SubElement(parent, 'list', type='Control', val='sub ' + key)
    atom(place, 'Label', label)
    atom(place, 'ShowLabel', 1)
    if menu:
        atom(place, 'PopupFace', 'option')
    atom(place, 'StartCollapsed', collapsed)
    atom(place, 'Hash', key)
    return sheet(key, label)


def ganged(parent, key, label):
    """A run of number fields that Modo links with its own gang button, as it does a transform's scale: with the
    button on, changing one changes the others with it, in proportion or to the same value."""
    place = ET.SubElement(parent, 'list', type='Control', val='sub ' + key)
    atom(place, 'Label', label)
    atom(place, 'ShowLabel', 0)
    atom(place, 'Style', 'gang')
    atom(place, 'StartCollapsed', 0)
    atom(place, 'Hash', key)
    result = ET.SubElement(attributes, 'hash', type='Sheet', key=key)
    atom(result, 'Label', label)
    atom(result, 'ShowLabel', 0)
    atom(result, 'Style', 'gang')
    return result


# The kinds of MoonRay item whose forms carry a Transform section.
PLACED = ('light', 'lightfilter', 'camera', 'geometry', 'volume')


def transform_section(form, name):
    """A Transform section in a form, laid out as Modo's own (itemproperties.cfg, locator-transform:sheet): Position,
    Rotation with its order, and Scale, each X, Y and Z in a run of fields, then the Reset, Freeze, Zero and Add menus.
    Modo's own section hides its rows for any item that is not one of Modo's; this one has the same commands without
    that filter. Each form has its own copy: Modo shows a section in one form only."""
    key = 'MoonRayEntity_%s_transform:sheet' % name
    section = nested(form, key, 'Transform')

    def run(part, label, style, controls):
        row_key = 'MoonRayEntity_%s_transform_%s:sheet' % (name, part)
        row = ET.SubElement(section if style == 'inlinegang' or part == 'menus' else menus, 'list', type='Control', val='sub ' + row_key)
        atom(row, 'Label', label)
        atom(row, 'ShowLabel', 1 if style == 'inlinegang' else 0)
        atom(row, 'Style', style)
        atom(row, 'StartCollapsed', 0)
        atom(row, 'Hash', row_key)
        fields = ET.SubElement(attributes, 'hash', type='Sheet', key=row_key)
        atom(fields, 'Label', label)
        atom(fields, 'Style', style)
        for command, text, tip in controls:
            control(fields, command, text, tip)
        return fields

    menus = None
    for channel, label, tip in (('pos', 'Position', 'Where the item is'), ('rot', 'Rotation', 'How the item is turned'), ('scl', 'Scale', 'How the item is sized')):
        controls = [('transform.channel %s.%s ?' % (channel, axis), ('%s %s' % (label, axis)) if axis == 'X' else axis, '%s, along %s' % (tip, axis))
                    for axis in 'XYZ']
        if channel == 'rot':
            controls.append(('transform.channel order ?', 'Order', 'The order the three turns are made in'))
        run(channel, label, 'inlinegang', controls)
    menus = run('menus', 'Reset and Freeze', 'inlinegang', [])
    for part, label, controls in (
            ('reset', 'Reset', [('transform.reset translation', 'Position', ''), ('transform.reset rotation', 'Rotation', ''),
                                ('transform.reset scale', 'Scale', ''), ('transform.reset shear', 'Shear', ''), ('transform.reset all', 'All', '')]),
            ('freeze', 'Freeze', [('transform.freeze translation', 'Position', ''), ('transform.freeze rotation', 'Rotation', ''),
                                  ('transform.freeze scale', 'Scale', ''), ('transform.freeze shear', 'Shear', ''), ('transform.freeze', 'All', '')]),
            ('zero', 'Zero', [('transform.zero translation', 'Position', ''), ('transform.zero rotation', 'Rotation', ''),
                              ('transform.zero scale', 'Scale', ''), ('transform.zero', 'All', '')]),
            ('add', 'Add', [('transform.add type:pos', 'Position', ''), ('transform.add type:rot', 'Rotation', ''), ('transform.add type:scl', 'Scale', '')])):
        run(part, label, 'popup', controls)




# The sizes of a thing that are changed together: its width and height, and its depth where it has one.
SIZES = ('width', 'height', 'depth')


# The menu: a submenu per kind of object. layout.cfg places this sheet in the kit's MoonRay menu.
menu = sheet('MoonRayEntityMenu:sheet', 'Add MoonRay Item')
categories = {}
ORDER = ('light', 'lightfilter', 'camera', 'geometry', 'volume', 'atmospherics', 'displayfilter')
# Items the menu groups apart from their kind, which is unchanged everywhere else (their forms, how they render): the
# sky's own effects (the user, 2026-12-11: "a new group called Atmospherics"), the rain and its bows, glories and coronas.
MENU_GROUPS = {name: ('atmospherics', 'Atmospherics') for name in ('RainVolume', 'FogVolume', 'IceCloudVolume', 'IridescentCloudVolume')}


def menu_group(name):
    return MENU_GROUPS.get(name, (catalog[name]['category'], catalog[name]['category_label']))


def added_by_patches():
    """The files the kit's MoonRay patches add (paths within their repository, as dso/camera/TiltShiftCamera/...)."""
    added = set()
    for patch in sorted((root / 'patches/native-windows').rglob('*.patch')):
        header = None
        for line in patch.read_text(encoding='utf-8', errors='replace').splitlines():
            if line.startswith('diff --git a/'):
                header = line.split()[2][2:]
            elif line.startswith('new file mode') and header:
                added.add(header)
    return added


ADDED = added_by_patches()


def proposal(name):
    """The user, 2026-12-19: "have our custom entities have a '*' starting it to signify they're proposals rather than
    actual dreamworks entities". A class of the kit's own (its catalog source the kit, or a MoonRay volume of the kit's,
    as RainVolume), or one the kit's MoonRay patches add (TiltShiftCamera): the menu shows it starting with '*'."""
    source = catalog[name].get('source', '')
    if not source.startswith('upstream/'):
        return True
    return '/dso/' in source and 'dso/' + source.split('/dso/', 1)[1] in ADDED


for name in sorted(catalog, key=lambda name: (ORDER.index(menu_group(name)[0]), name)):
    group, label = menu_group(name)
    if group not in categories:
        categories[group] = nested(menu, 'MoonRayEntityMenu_%s:sheet' % group, label, menu=True)
    assert proposal(name) == (name in entities.PROPOSED), name + ': entities.PROPOSED does not say whose class it is'
    control(categories[group], 'moonray.entity.add ' + name, entities.titled(name),
            'A proposed candidate for extending MoonRay: a class written for this kit, not DreamWorks\' own' if proposal(name) else '')

# The forms, each shown only while an item of its type is selected and placed ahead of the
# locator's own tabs, with a section per group of attributes; all but the first start closed.
# Every control is the item's own channel, so Modo draws what suits it.

for i, name in enumerate(sorted(catalog)):
    form = sheet('MoonRayEntity%d:sheet' % i, entities.titled(name))
    if entities.package_of(name):
        # A MoonRay camera with a view, or a MoonRay light, is Modo's own camera or light with the class's package: its
        # form shows for the package.
        atom(form, 'FilterCommand', 'item.withPackageIsSelected {%s}' % entities.package_of(name))
    else:
        atom(form, 'FilterCommand', 'item.withTypeIsSelected {%s} testSupertypes:true' % entities.item_type(name))
    # Without this a form shown by a command never becomes the tab in front.
    atom(form, 'FilterCommandPriorityInfluencesTabChoice', 1)
    atom(form, 'Group', 'itemprops')
    ET.SubElement(ET.SubElement(form, 'hash', type='InCategory', key='itemprops:general#head'), 'atom', type='Ordinal').text = '40'
    if catalog[name]['category'] in PLACED and not entities.native_type(name):
        # Modo shows its Transform section (position, rotation and scale, each as X, Y and Z) only for its own kinds
        # of item; its rows hide themselves for any other. A MoonRay light or camera is given rows of the same
        # commands, which work on the item selected.
        transform_section(form, name)
    groups = {}
    # A camera's switch to the Modo camera's lens comes first, in a section of its own that starts open, and a VDB
    # shape's static (one file or a sequence) just after its file; the commands keep their numbers (j).
    keys = [channel[0] for channel in entities.channels(name)]

    def place(entry):
        j, key = entry[0], entry[1][0]
        return (key != 'modo_lens', keys.index('model') + 0.5 if name == 'VdbGeometry' and key == 'static' and 'model' in keys else j)
    ordered = sorted(enumerate(entities.channels(name)), key=place)
    for j, (key, channel, kind, default, choices) in ordered:
        spec = dict(catalog[name]['attributes'][key])
        if not (name == 'VintageCamera' and key == 'dof_aperture'):
            # The vintage camera's f-number says its own range.
            spec.update(REWORDED.get(key, {}))
        shown = entities.presentation(name, key)
        opens = [(k, ramp[0]) for k, ramp in enumerate(entities.RAMPS.get(name, [])) if key == ramp[1]]
        if shown == 'hidden' or (shown == 'ramp' and not opens):
            # Not for typing: a ramp's lists are edited together by one button, and the rest have nothing to choose from.
            continue
        if key in entities.native_size_keys(name):
            # A MoonRay light made a Modo light is sized by the Modo light's own channels (its Width and Height, Radius,
            # Cone and the rest, on Modo's own tab): its MoonRay size is not shown twice.
            continue
        group = spec.get('group', 'Parameters')
        if group not in groups:
            groups[group] = nested(form, 'MoonRayEntity_%s_%d:sheet' % (name, len(groups)), group, collapsed=1 if groups else 0)
            if name == 'VdbVolume' and len(groups) == 1:
                # MoonRay keeps a VDB volume's file on the VDB shape that names it: chosen here, it goes there.
                control(groups[group], 'moonray.entity.volumeFile', 'Load VDB File...',
                        'Choose the .vdb file this volume shows. MoonRay keeps the file on the VDB shape (dwVdbGeometry) that '
                        'names this volume; one is made if there is none.')
            if name == 'OceanPlaneGeometry' and group == 'Ocean':
                # A starting point for the sea (moonray_modo.ocean_presets; the user, 2026-12-12).
                control(groups[group], 'moonray.ocean.preset ?', 'Preset',
                        'A starting point for the sea: Calm, Light Breeze, Open Sea, Rough Sea, Storm, Long Swell, Lake or '
                        'Tropical Lagoon sets the wind, waves, swell, foam, colours and roughness below at once (one undo). '
                        'Change any of them after; the popup then shows Custom.')
            if atmosphere_presets.GROUPS.get(name) == group:
                # The atmospherics' starting points (moonray_modo.atmosphere_presets; the user, 2026-12-19).
                control(groups[group], atmosphere_presets.COMMANDS[name] + ' ?', 'Preset', atmosphere_presets.tip(name))
            for kind, cls in vintage_presets.CLASSES.items():
                # The vintage lenses', glasses' and films' (moonray_modo.vintage_presets; the user, 2026-12-24).
                if cls == name and vintage_presets.GROUPS[kind] == group:
                    control(groups[group], vintage_presets.COMMANDS[kind] + ' ?', 'Preset', vintage_presets.tip(kind))
        label = spec.get('label', key.replace('_', ' '))
        tip = brief(spec.get('comment', ''))
        channel_control = 'item.channel %s$%s ?' % (entities.channel_owner(name), channel)
        if opens:
            # The three lists of a ramp are one thing to edit; this opens the editor on them together.
            for k, ramp_label in opens:
                control(groups[group], 'moonray.entity.ramp%d_%d' % (i, k), 'Edit ' + ramp_label + '...',
                        'Edit the stops, their values and how each blends into the next')
            continue
        if shown == 'choice':
            # Named values: a popup drawn by a command.
            control(groups[group], 'moonray.entity.choice%d_%d ?' % (i, j), label, tip)
        elif shown in ('file', 'clip', 'grid', 'label', 'material', 'uv'):
            # What used to be typed: a file from a dialog, or a choice of what the scene or the file holds.
            how = {'file': 'Choose a file, or none',
                   'clip': "One of Modo's loaded images, or Load image... to choose a file, which is added to Modo's images",
                   'grid': "One of the grids in this item's volume file",
                   'label': 'A name already in use in the scene, or a new one', 'material': 'One of the materials of the scene',
                   'uv': 'One of the UV maps of the scene'}[shown]
            control(groups[group], 'moonray.entity.option%d_%d ?' % (i, j), label, '. '.join(part for part in (tip, how) if part))
        elif shown == 'pick':
            # One other MoonRay item: a popup of those in the scene.
            control(groups[group], 'moonray.entity.pick%d_%d ?' % (i, j), label,
                    '. '.join(part for part in (tip, 'Choose one in the scene, or make a new one') if part))
        elif shown == 'list':
            # Several: popups to attach and detach. The detach list shows what is attached.
            one = {'light_filters': 'light filter', 'references': 'geometry'}.get(key, label)
            control(groups[group], 'moonray.entity.append%d_%d ?' % (i, j), 'add ' + one,
                    'Attach a %s: one already in the scene, or a new one made here' % one)
            control(groups[group], 'moonray.entity.remove%d_%d ?' % (i, j), 'attached ' + label, 'What is attached. Choose one to detach it; the item stays in the scene')
        elif key in SIZES and all(side in catalog[name]['attributes'] for side in SIZES[:2]):
            # Width and height (and depth) stand together under Modo's gang button, to be scaled as one.
            if 'sizes' not in groups:
                groups['sizes'] = ganged(groups[group], 'MoonRayEntity_%s_sizes:sheet' % name, 'Size')
                # All of them now, in the order they are spoken of rather than that of the alphabet.
                held = {k: c for k, c, _, _, _ in entities.channels(name)}
                for side in SIZES:
                    if side in held:
                        about = catalog[name]['attributes'][side]
                        control(groups['sizes'], 'item.channel %s$%s ?' % (entities.channel_owner(name), held[side]), about.get('label', side), brief(about.get('comment', '')))
        elif key == 'modo_render_camera' and catalog[name]['category'] == 'camera':
            # Kept to one camera, as the preview window's camera popup keeps it (moonray.camera.through): set on the
            # channel itself, two cameras could be on at once and the scene could not be read.
            control(groups[group], 'moonray.camera.through ?', label,
                    'Render through this camera. Turning it on turns it off on the other MoonRay cameras; off, the Modo camera renders')
        else:
            control(groups[group], channel_control, label, tip)
        if key == 'modo_size' and name in entities.CURTAINS:
            # The curtain sized to the camera's frame (lxserv/moonray_volume_fit.py; the user, 2026-12-14).
            control(groups[group], 'moonray.volume.fitCamera', 'Fit to Camera',
                    "Bring the curtain in front of the render camera, facing it and filling its frame, wherever it stands now. "
                    "Its depth and its distance from the camera stay, and its bows, rings and halos stay where they are in the "
                    "sky. One undo.")
ET.indent(config)
ET.ElementTree(config).write(str(kit / 'entities.cfg'), encoding='utf-8', xml_declaration=True)
print('Generated the menu and forms for', len(catalog), 'MoonRay classes')
