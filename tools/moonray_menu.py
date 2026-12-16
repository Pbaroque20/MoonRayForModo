# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Keep the kit's MoonRay menu in order: the MoonRay items submenu, dividers between groups of
entries, and plain characters in what the menu and forms display.

The menu lives in layout.cfg beside forms this module does not touch, so it edits the text in
place rather than writing the file out again. tools/install_moonlightipr.py applies it to the
installed kit; run this file to apply it to the checkout.
"""
import re
import sys
from pathlib import Path

ENTRY = ('      <list type="Control" val="sub MoonRayEntityMenu:sheet"><atom type="Label">Add MoonRay Item</atom>'
         '<atom type="ShowLabel">1</atom><atom type="PopupFace">option</atom><atom type="Hash">MoonRayEntityMenu:sheet</atom></list>')
# The menu, top to bottom: what is done most at the top, each group about one thing. None is a divider.
MENU = (
    # Looking at the scene.
    ('cmd moonray.page preview', 'Open Preview', 'preview'),
    ('cmd moonray.dock', 'Use MoonRay in Current Viewport', 'dock'),
    ('cmd moonray.graph.open', 'Open MoonShine Graph Editor', 'graphopen'),
    ('cmd moonray.graph.dock', 'Use Graph Editor in Current Viewport', 'graphdock'),
    ('cmd moonray.page stop', 'Stop Rendering', 'stop'),
    None,
    # Rendering it to files.
    ('cmd moonray.page final', 'Render EXR...', 'final'),
    ('cmd moonray.page animation', 'Render Animation...', 'animation'),
    ('cmd moonray.page playblast', 'MoonLightIPR Playblast...', 'playblast'),
    ('cmd moonray.page bake', 'Bake Selected Mesh to Texture...', 'bake'),
    None,
    # How it renders.
    ('cmd moonray.page settings', 'Render Settings', 'settings'),
    ('cmd moonray.page objects', 'Light Links, Emitters and Volumes...', 'objects'),
    ('cmd moonray.page outputs', 'Light Path Expressions...', 'outputs'),
    ('cmd moonray.page colors', 'Color Spaces and Texture Cache...', 'colors'),
    ('cmd moonray.page preferences', 'Preview Preferences...', 'preferences'),
    None,
    # Making things.
    ('cmd moonray.material.assign', 'Assign MoonShine Material to Mesh', 'assign'),
    # Shader Tree images into MoonShine graphs: the open scene, or a scene opened for it (shader_tree_dialog).
    ('cmd moonray.material.shaderTreeToMoonShine', 'Shader Tree -&gt; MoonShine...', 'shader_tree_moonshine'),
    ('cmd moonray.material.selectedToMoonShine', 'Shader Tree -&gt; MoonShine (Selected)', 'selected_moonshine'),
    ('cmd moonray.material.moonShineToShaderTree', 'MoonShine -&gt; Shader Tree (Revert)...', 'moonshine_shader_tree'),
    # Modo's materials' Rounded Edge Width onto each mesh's MoonRay tab, or off it again (round_transfer.py).
    ('cmd moonray.roundEdges.transferDialog', 'Transfer Modo Rounded Edges Values to MoonRay Meshes...', 'round_transfer'),
    ('sub MoonRayEntityMenu:sheet', 'Add MoonRay Item', None),
    ('cmd moonray.camera.convert', 'Convert Camera to MoonRay Camera...', 'convert_camera'),
    ('cmd moonray.library', 'Asset Library...', 'library'),
    None,
    # Bringing things in and sending them out.
    ('cmd moonray.rdl.import', 'Import MoonRay Scene (RDL)...', 'rdl_import'),
    ('cmd moonray.material.importMaterialX', 'Import MaterialX Material...', 'materialx'),
    # Convert LXO to RDL, where Export as MoonRay Scene was: installed menus have the one swapped for the other here.
    ('cmd moonray.lxo.convert', 'Convert LXO to RDL...', 'lxo_convert'),
    None,
    # The scene's files.
    ('cmd moonray.page report', 'Report Scene Assets...', 'report'),
    ('cmd moonray.assets.relink', 'Relink Missing Images...', 'relink'),
    # The Links panel: meshes linked to .lxo files of their own (Scene Proxies).
    ('cmd moonray.links', 'Links...', 'links'),
    ('cmd moonray.page package', 'Package Render Scene...', 'package'),
    ('cmd moonray.page package_sequence', 'Package Animation...', 'package_sequence'),
    None,
    ('cmd moonray.page log', 'Render Log', 'log'),
    # The engine report window (engine_report.py; the user, 2026-12-14: "add report a problem to moonray menu tab"),
    # after Terminal and Rhizome as those are put in (terminal_entry, rhizome_entry).
    ('cmd moonray.reportProblem', 'Report a Problem...', 'report_problem'),
    ('cmd moonray.preview.reset', 'Reset Preview Window...', 'reset_preview'),
    ('cmd moonray.cache.clear', 'Clear Caches (Keep Shaders)...', 'clear_caches'),
    ('cmd moonray.cache.clearAll', 'Clear All Caches...', 'clear_all_caches'),
    ('cmd moonray.about', 'About MoonRay for Modo...', 'about'))
DIVIDER = '      <list type="Control" val="div "><atom type="Hash">MoonRayMenu_divider%d:control</atom></list>'
# Modo's menu drew these as stray letters and bars.
PLAIN = (('…', '...'), ('—', '-'), ('–', '-'))


def closing(lines, start):
    """Where the sheet that opens at start closes: the first closing tag at its own indent."""
    indent = lines[start][:len(lines[start]) - len(lines[start].lstrip())]
    return next(i for i in range(start + 1, len(lines)) if lines[i].rstrip() == indent + '</hash>')


def tidy(text):
    """Return layout.cfg's text with the menu put in order; text that is already in order comes back unchanged."""
    eol = '\r\n' if '\r\n' in text else '\n'
    for odd, usual in PLAIN:
        text = text.replace(odd, usual)
    lines = text.split(eol)
    # Only within the menu's own sheet, which ends at its closing tag.
    start = next((i for i, line in enumerate(lines) if 'key="MoonRayForModoMenu:sheet"' in line), None)
    if start is None:
        return text
    end = closing(lines, start)
    # Every entry of the menu is written out again from MENU, in its order.
    first = next((i for i in range(start, end) if '<list type="Control"' in lines[i]), None)
    if first is None:
        return eol.join(lines)
    built, number = [], 0
    for entry in MENU:
        if entry is None:
            built.append(DIVIDER % number)
            number += 1
        elif entry[2] is None:
            built.append(ENTRY)
        else:
            built.append('      <list type="Control" val="%s"><atom type="Label">%s</atom><atom type="Hash">MoonRayMenu_%s:control</atom></list>' % entry)
    lines[first:end] = built
    return eol.join(lines)


CURVE_ROWS = (
    ('curves', 'Render Curves as Tubes', 'Requires object overrides. Curves, splines and line polygons of this mesh render as round tubes, '
     'all of one material as a single curve geometry.'),
    ('curve_root_width', 'Curve Width at Root (mm)', 'The width of each strand where it starts.'),
    ('curve_tip_width', 'Curve Width at Tip (mm)', 'The width of each strand where it ends. Zero comes to a point.'),
    ('curve_envelope', 'Curve Envelope', 'How the width goes from root to tip along the length: 1 is an even taper, higher keeps the root '
     'width for longer, lower thins early.'),
    ('curve_samples', 'Samples per Curve Bend', 'How finely a spline is followed. Line polygons are used as they are.'),
    ('curve_uv', 'Curve UVs along Length', 'Gives each strand UVs for textures: V runs 0 at the root to 1 at the tip by length, U tells '
     'the strands apart.'))


HAIR_ROWS = (
    ('hair', 'Grow Hair from Curves', 'Requires object overrides. The curves of this mesh become guides: many strands are grown from each when the scene '
     'is rendered. They take the curve widths above, made thinner where needed to keep the strands of a cluster apart.'),
    ('hair_scalp', 'Hair Scalp', 'The mesh the hair grows on. Every root is held to its surface, so no strand floats above it or starts inside it.'),
    ('hair_mode', 'Hair Grows', 'Around each guide: strands follow that guide and gather toward it, as locks. Between guides: each strand is '
     'shaped by the guides nearest it and fills the space between them, as fur.'),
    ('hair_count', 'Strands per Guide', 'How many strands are grown from each guide.'),
    ('hair_width', 'Cluster Width at Root (mm)', 'How far from its guide a strand may start. 0 sizes it from the guides: a sixth of their length.'),
    ('hair_clump', 'Cluster Closes toward Tip', 'Around each guide: 0 keeps the strands as far apart as at the root, 1 brings them to the guide at its tip.'),
    ('hair_length', 'Length Variation', 'How much shorter than its guide a strand may be: 0 for none, 0.3 for up to 30%.'),
    ('hair_seed', 'Hair Seed', 'Another number grows other hair from the same guides. The same number always grows the same hair.'),
    ('hair_guides', 'Render Guides Too', 'Render the guide curves themselves along with the hair grown from them.'))


ROUND_ROW = ('curve_round', 'Round Curves', 'Renders each strand as a true tube, with a tube\'s shading across its width. Off, strands are flat ribbons '
     'that turn to face the view: quicker, and the same to look at when they are as thin as hair.')


BASIS_ROW = ('curve_basis', 'Line Points Are', 'The line itself: strands run from point to point. Bezier or B-spline control points: '
             'MoonRay draws a smooth curve from them, which a B-spline does not pass through. A curve from a MoonRay scene comes in this way.')


def rdl_entry(text):
    """Import MoonRay Scene in the MoonRay menu, after Import MaterialX Material; unchanged if it is there."""
    anchor = '<list type="Control" val="cmd moonray.material.importMaterialX">'
    if 'cmd moonray.rdl.import' in text or text.count(anchor) != 1:
        return text
    end = text.index('</list>', text.index(anchor)) + len('</list>')
    eol = '\r\n' if '\r\n' in text else '\n'
    return text[:end] + eol + '      <list type="Control" val="cmd moonray.rdl.import"><atom type="Label">Import MoonRay Scene (RDL)...</atom></list>' + text[end:]


def lxo_convert_entry(text):
    """Convert LXO to RDL in the MoonRay menu, after Export as MoonRay Scene; unchanged if it is there, or there is no
    Export as MoonRay Scene."""
    anchor = '<list type="Control" val="cmd moonray.scene.export">'
    if 'cmd moonray.lxo.convert' in text or text.count(anchor) != 1:
        return text
    end = text.index('</list>', text.index(anchor)) + len('</list>')
    eol = '\r\n' if '\r\n' in text else '\n'
    return (text[:end] + eol + '      <list type="Control" val="cmd moonray.lxo.convert"><atom type="Label">Convert LXO to RDL...</atom>'
            '<atom type="Hash">MoonRayMenu_lxo_convert:control</atom></list>' + text[end:])


def context_menus(text):
    """The kit's right-click entries in Modo's Item List (a camera made into a MoonRay camera, a MoonRay material for a
    mesh), as the checkout's layout.cfg has them, at the head of the attributes; unchanged if they are there."""
    if 'MoonRayCameraContext:sheet' in text or '<atom type="Attributes">' not in text:
        return text
    source = (Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/layout.cfg').read_bytes().decode('utf-8').replace('\r\n', '\n')
    begin = source.index('    <!-- Right-clicking a camera in the Item List')
    # The sheet's own closing tag, at its indent: the first </hash> after its key closes its InCategory.
    end = source.index(chr(10) + '    </hash>', source.index('key="MoonRayMeshContext:sheet"')) + len(chr(10) + '    </hash>')
    eol = '\r\n' if '\r\n' in text else '\n'
    block = source[begin:end].replace('\n', eol)
    head = text.index('<atom type="Attributes">') + len('<atom type="Attributes">')
    return text[:head] + eol + block + text[head:]


def shader_tree_entries(text):
    """Convert to MoonShine Network in the Shader Tree's right-click menus of a material and of a group (their sheets as
    the checkout's layout.cfg has them), before the MoonRay menu's sheet; unchanged if they are there."""
    if 'MoonRayShaderTreeContext:sheet' in text:
        return text
    menu = '    <hash type="Sheet" key="MoonRayForModoMenu:sheet">'
    if text.replace('\r\n', '\n').count(menu) != 1:
        return text
    source = (Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/layout.cfg').read_bytes().decode('utf-8').replace('\r\n', '\n')
    begin = source.index('    <!-- Right-clicking a material or a group in the Shader Tree')
    block = source[begin:source.index(menu)]
    eol = '\r\n' if '\r\n' in text else '\n'
    at = text.index(menu.replace('\n', eol))
    return text[:at] + block.replace('\n', eol) + text[at:]


def camera_revert_entry(text):
    """Change to Modo Camera in the Item List's right-click menu of a camera, after Convert to MoonRay Camera, each
    shown only where it applies; unchanged if it is there."""
    old = ('<list type="Control" val="cmd moonray.camera.convert"><atom type="Label">Convert to MoonRay Camera...</atom>'
           '<atom type="Hash">MoonRayContext_convert_camera:control</atom></list>')
    if 'cmd moonray.camera.revert' in text or text.count(old) != 1:
        return text
    eol = chr(13) + chr(10) if chr(13) + chr(10) in text else chr(10)
    return text.replace(old, old.replace('<atom type="Hash">', '<atom type="ShowWhenDisabled">0</atom><atom type="Hash">') + eol +
                        '      <list type="Control" val="cmd moonray.camera.revert"><atom type="Label">Change to Modo Camera</atom>'
                        '<atom type="ShowWhenDisabled">0</atom><atom type="Hash">MoonRayContext_revert_camera:control</atom></list>')


def area_light_entries(text):
    """Convert to MoonRay Rect Light in the Item List's right-click menu of an area light (its sheet as the checkout's
    layout.cfg has it, before the mesh's), and in the MoonRay menu after Convert Camera to MoonRay Camera; each unchanged
    if it is there."""
    eol = '\r\n' if '\r\n' in text else '\n'
    source = (Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/layout.cfg').read_bytes().decode('utf-8').replace('\r\n', '\n')
    mesh = '    <!-- Right-clicking a mesh in the Item List'
    if text.count(mesh) == 1:
        # Each light kind's sheet (area, point, spot, directional, cylinder, dome, mesh light, portal), each added if missing.
        begin = source.index('    <!-- Right-clicking an area light in the Item List')
        region = source[begin:source.index(mesh)]
        for block in ['    <!--' + part for part in region.split('    <!--') if part.strip()]:
            key = block[block.index('key="') + 5:block.index('"', block.index('key="') + 5)]
            if key not in text:
                at = text.index(mesh)
                text = text[:at] + block.replace('\n', eol) + text[at:]
    anchor = '<list type="Control" val="cmd moonray.camera.convert"><atom type="Label">Convert Camera to MoonRay Camera...</atom>'
    if 'MoonRayMenu_convert_area_light' not in text and text.count(anchor) == 1:
        end = text.index('</list>', text.index(anchor)) + len('</list>')
        text = (text[:end] + eol + '      <list type="Control" val="cmd moonray.light.convert"><atom type="Label">Convert Area Light to MoonRay Rect Light</atom>'
                '<atom type="Hash">MoonRayMenu_convert_area_light:control</atom></list>' + text[end:])
    return text


def viewport_title(text):
    """The preview set into Modo's layout is titled MoonRay; its own window keeps MoonRay Preview."""
    return text.replace('<atom type="ViewportTitle">MoonRay Preview</atom>', '<atom type="ViewportTitle">MoonRay</atom>')


def playblast_entry(text):
    """MoonLightIPR Playblast in the MoonRay menu, after Render Animation; unchanged if it is there."""
    anchor = '<list type="Control" val="cmd moonray.page animation">'
    if 'cmd moonray.page playblast' in text or text.count(anchor) != 1:
        return text
    end = text.index('</list>', text.index(anchor)) + len('</list>')
    eol = '\r\n' if '\r\n' in text else '\n'
    return (text[:end] + eol + '      <list type="Control" val="cmd moonray.page playblast"><atom type="Label">MoonLightIPR Playblast...</atom>'
            '<atom type="Hash">MoonRayMenu_playblast:control</atom></list>' + text[end:])


def terminal_entry(text):
    """Terminal in the MoonRay menu, after Render Log; unchanged if it is there."""
    anchor = '<list type="Control" val="cmd moonray.page log">'
    if 'cmd moonray.terminal' in text or text.count(anchor) != 1:
        return text
    end = text.index('</list>', text.index(anchor)) + len('</list>')
    eol = '\r\n' if '\r\n' in text else '\n'
    return (text[:end] + eol + '      <list type="Control" val="cmd moonray.terminal"><atom type="Label">Terminal</atom>'
            '<atom type="Hash">MoonRayMenu_terminal:control</atom></list>' + text[end:])


def camera_sequence_entry(text):
    """Camera Sequence in the MoonRay menu, after Render Animation; unchanged if it is there."""
    anchor = '<list type="Control" val="cmd moonray.page animation">'
    if 'cmd moonray.page cameras' in text or text.count(anchor) != 1:
        return text
    end = text.index('</list>', text.index(anchor)) + len('</list>')
    eol = '\r\n' if '\r\n' in text else '\n'
    return (text[:end] + eol + '      <list type="Control" val="cmd moonray.page cameras"><atom type="Label">Camera Sequence...</atom>'
            '<atom type="Hash">MoonRayMenu_cameras:control</atom></list>' + text[end:])



RHIZOME_ROW = ('<list type="Control" val="cmd moonray.rhizome"><atom type="Label">Rhizome: Decentralized Rendering</atom>'
               '<atom type="Hash">MoonRayMenu_rhizome:control</atom></list>')


def rhizome_entry(text):
    """Rhizome: Decentralized Rendering in the MoonRay menu, right after Terminal. An entry elsewhere (after Camera
    Sequence, where it was first put) or under an earlier label (Rhizome: Render Across Machines...) is replaced by it
    there. Unchanged when it is there already, or there is no Terminal."""
    anchor = '<list type="Control" val="cmd moonray.terminal">'
    if text.count(anchor) != 1:
        return text
    eol = '\r\n' if '\r\n' in text else '\n'
    after = text.index('</list>', text.index(anchor)) + len('</list>')
    if text[after:].lstrip(' \t\r\n').startswith(RHIZOME_ROW) and text.count('val="cmd moonray.rhizome"') == 1:
        return text
    # Every entry of it taken out, whatever its label, its line with it.
    row = '<list type="Control" val="cmd moonray.rhizome">'
    while row in text:
        at = text.index(row)
        start = text.rfind('\n', 0, at) + 1
        end = text.index('\n', at) + 1 if '\n' in text[at:] else len(text)
        text = text[:start] + text[end:]
    after = text.index('</list>', text.index(anchor)) + len('</list>')
    return text[:after] + eol + '      ' + RHIZOME_ROW + text[after:]

def round_control(text):
    """The mesh form's round-curves and curve-basis controls, after the curve UV control; each unchanged if it is there."""
    anchor = '<list type="Control" val="cmd moonray.object.curve_uv ?">'
    eol = '\r\n' if '\r\n' in text else '\n'
    for row in (BASIS_ROW, ROUND_ROW):
        if 'cmd moonray.object.%s ?' % row[0] in text or text.count(anchor) != 1:
            continue
        end = text.index('</list>', text.index(anchor)) + len('</list>')
        text = text[:end] + eol + '      <list type="Control" val="cmd moonray.object.%s ?"><atom type="Label">%s</atom><atom type="Tooltip">%s</atom></list>' % row + text[end:]
    return text


def curve_controls(text):
    """The mesh form's curve controls, after the last of its subdivision controls; unchanged if they are there."""
    anchor = '<list type="Control" val="cmd moonray.object.adaptive_error ?">'
    if 'cmd moonray.object.curves ?' in text or text.count(anchor) != 1:
        return worded(round_control(hair_controls(text)))
    end = text.index('</list>', text.index(anchor)) + len('</list>')
    eol = '\r\n' if '\r\n' in text else '\n'
    rows = ''.join(eol + '      <list type="Control" val="cmd moonray.object.%s ?"><atom type="Label">%s</atom><atom type="Tooltip">%s</atom></list>' % row
                   for row in CURVE_ROWS)
    return worded(round_control(hair_controls(text[:end] + rows + text[end:])))


def worded(text):
    """The curve and hair controls that are already in the form, labelled and explained as they now are here."""
    for key, label, tip in CURVE_ROWS + HAIR_ROWS:
        text = re.sub(r'(<list type="Control" val="cmd moonray\.object\.%s \?">)<atom type="Label">[^<]*</atom><atom type="Tooltip">[^<]*</atom>' % re.escape(key),
                      lambda found: '%s<atom type="Label">%s</atom><atom type="Tooltip">%s</atom>' % (found.group(1), label, tip), text)
    return text


def hair_controls(text):
    """The mesh form's hair controls, after its curve controls; unchanged if they are there."""
    anchor = '<list type="Control" val="cmd moonray.object.curve_uv ?">'
    if 'cmd moonray.object.hair ?' in text or text.count(anchor) != 1:
        return text
    end = text.index('</list>', text.index(anchor)) + len('</list>')
    eol = '\r\n' if '\r\n' in text else '\n'
    rows = ''.join(eol + '      <list type="Control" val="cmd moonray.object.%s ?"><atom type="Label">%s</atom><atom type="Tooltip">%s</atom></list>' % row
                   for row in HAIR_ROWS)
    return text[:end] + rows + text[end:]


if __name__ == '__main__':
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/layout.cfg'
    before = path.read_bytes().decode('utf-8')
    # As tools/install_moonlightipr.py applies it to an installed kit.
    after = rdl_entry(curve_controls(tidy(before)))
    if after != before:
        path.write_bytes(after.encode('utf-8'))
    print('Menu in order:', path)


GRAPH_ROW = ('<list type="Control" val="cmd moonray.graph.dock"><atom type="Label">Use Graph Editor in Current Viewport</atom>'
             '<atom type="Hash">MoonRayMenu_graphdock:control</atom></list>')
GRAPH_VIEW = ('<hash type="customview" key="base.MoonRayGraphViewport" val="listed">{eol}'
              '      <atom type="Identifier">MoonRayForModo:graphview</atom>{eol}'
              '      <atom type="Server">MoonRayGraphView</atom>{eol}'
              '      <atom type="ViewportTitle">MoonShine Graph</atom>{eol}'
              '      <atom type="ViewportClass">vpapplication</atom>{eol}'
              '    </hash>')


def graph_dock_entry(text):
    """The docked graph editor (graph_dock): its viewport, after MoonRay's own, and Use Graph Editor in Current Viewport
    in the MoonRay menu after Use MoonRay in Current Viewport. Each unchanged where it is there already, or where what
    it goes after is not."""
    eol = '\r\n' if '\r\n' in text else '\n'
    view = '<hash type="customview" key="base.MoonRayForModoViewport"'
    if 'key="base.MoonRayGraphViewport"' not in text and text.count(view) == 1:
        end = text.index('</hash>', text.index(view)) + len('</hash>')
        text = text[:end] + eol + '    ' + GRAPH_VIEW.format(eol=eol) + text[end:]
    anchor = '<list type="Control" val="cmd moonray.dock">'
    if 'val="cmd moonray.graph.dock"' not in text and text.count(anchor) == 1:
        end = text.index('</list>', text.index(anchor)) + len('</list>')
        text = text[:end] + eol + '      ' + GRAPH_ROW + text[end:]
    return text
