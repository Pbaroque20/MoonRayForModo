# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Scene-owned settings; writes are invoked inside undoable Modo commands."""
import base64
import json
import modo
from . import options

TAG = 'MRAY'
# A native MoonRay material added from the Shader Tree's Add Layer list is an item of a type
# named for its shader; one assigned to a mesh is an advancedMaterial that records its shader.
LAYER_PREFIX = 'material.dw.'
# The Add Layer entries that stand for those materials in the Shader Tree's list, and become them when chosen.
ENTRY_PREFIX = 'material.moonrayAdd'
# A material brought in from a MaterialX file: a type of its own in the Shader Tree, to tell it from the rest.
MATERIALX_TYPE = 'material.mtlx'
MATERIAL_TYPES = ('advancedMaterial', 'material.moonrayMoonShine', 'material.moonrayMaterialX')


def is_material(item):
    """Whether an item is a material the plugin renders: Modo's own, or one of the kinds the plugin adds to the Shader Tree."""
    kind = item.type
    return kind in MATERIAL_TYPES or kind.startswith(LAYER_PREFIX) or kind == MATERIALX_TYPE


# Settings being tried out in an editor that is still open, by the material's identity: {identity: {setting:
# value}}. They are read as the material's own, so that the preview shows them, and are written nowhere: the
# editor keeps them with write() when it is accepted, and drops them when it is not.
LIVE = {}


def try_out(items, parameters):
    """Have these materials read with these settings until given_up(), and tell the preview windows to look."""
    for item in items:
        LIVE[item.id] = dict(parameters)
    looked_at(items)


def given_up(items):
    """The materials are read as they are stored again."""
    for item in items:
        LIVE.pop(item.id, None)
    looked_at(items)


def looked_at(items):
    """Tell the preview windows that these materials are to be read again, as an edit in Modo would."""
    try:
        from .panel import live_panels
        for widget in live_panels():
            widget.changes.items.update(item.id for item in items)
    except Exception:
        pass


def layer_shader(item):
    """The shader an Add Layer material is, or '' for any other item."""
    kind = item.type
    return kind[len(LAYER_PREFIX):] if kind.startswith(LAYER_PREFIX) else ''


# read(item) kept for looking at, by the item, its tag and what is being tried out on it (LIVE): each control of a
# material's form shows its value from it, a DwaBaseMaterial's hundred and more at every refresh of the Properties panel,
# which parsed the tag each time.
_PEEKED = {}


def peek(item):
    """read(item) for reading values only, never to be changed: the same dict while the tag and what is tried out on
    the item stay as they are. A material whose colour is Modo's diffuse (diffuse_linked) is read anew each time, as
    that colour changes with no change to the tag."""
    try:
        text = item.readTag(TAG)
    except (LookupError, RuntimeError, AttributeError, TypeError):
        text = None
    try:
        tried = LIVE.get(item.id) if LIVE else None
        key = (item.id, item.type, text, json.dumps(tried, sort_keys=True) if tried else None)
    except (LookupError, RuntimeError, AttributeError, TypeError, ValueError):
        return read(item)
    held = _PEEKED.get(key)
    if held is None:
        held = read(item)
        if held.get('diffuse_linked'):
            return held
        if len(_PEEKED) > 2048:
            _PEEKED.clear()
        _PEEKED[key] = held
    return held


def read(item):
    try:
        data = json.loads(item.readTag(TAG))
        data = data if isinstance(data, dict) else {}
    except (LookupError, RuntimeError, ValueError, TypeError):
        data = {}
    try:
        shader = layer_shader(item)
    except (LookupError, RuntimeError, AttributeError):
        shader = ''
    try:
        imported = item.type == MATERIALX_TYPE
    except (LookupError, RuntimeError, AttributeError):
        imported = False
    if imported and not data.get('native_shader') and not data.get('node_graph'):
        # Until a file is loaded into it, it is the plain material a MaterialX surface becomes.
        data.update(shader='DwaBaseMaterial', moonshine_override=True, native_shader='DwaBaseMaterial')
        data.setdefault('native_parameters', {})
    if shader and not data.get('native_shader') and not data.get('node_graph'):
        # Its type says what it is, before anything has been written to it.
        data.update(shader='DwaBaseMaterial', moonshine_override=True, native_shader=shader)
        data.setdefault('native_parameters', {})
    try:
        tried = LIVE.get(item.id) if LIVE else None
    except (LookupError, RuntimeError, AttributeError):
        tried = None
    if tried:
        data['native_parameters'] = dict(data.get('native_parameters') or {}, **tried)
        graph = data.get('node_graph')
        if graph and graph.get('root') in graph.get('nodes', {}):
            # The graph editor's output node is the same material.
            node = graph['nodes'][graph['root']]
            node['parameters'] = dict(node.get('parameters') or {}, **tried)
    if data.get('diffuse_linked'):
        # Its colour is Modo's diffuse (material_diffuse), though not over a colour being tried out.
        try:
            from .material_diffuse import read_linked
            data = read_linked(item, data)
            if tried:
                data['native_parameters'] = dict(data.get('native_parameters') or {}, **tried)
                graph = data.get('node_graph')
                if graph and graph.get('root') in graph.get('nodes', {}):
                    node = graph['nodes'][graph['root']]
                    node['parameters'] = dict(node.get('parameters') or {}, **tried)
        except (LookupError, RuntimeError, AttributeError):
            pass
    if data.get('native_shader') and not data.get('node_graph'):
        # What the plugin starts such a material with, where it has not been set: a toon material's toon look.
        from .node_defaults import STARTS, started
        if data['native_shader'] in STARTS:
            data['native_parameters'] = started(data['native_shader'], data.get('native_parameters'))
    return data


# A material carries a package named for its native shader. Modo brings a form to the front by
# what its own selection filters report, and those can test for a package.
SHADER_PACKAGE = 'moonray.shader.'


def mark_shader(item, values):
    """Keep the one package that names the material's native shader, and no other. A graph's new output changes it with
    the material selected: Modo lets go of an item whose packages change, and its form with it, so it is selected again."""
    try:
        if item.type != 'advancedMaterial' and not layer_shader(item):
            return
        from . import material_override, shader_library
        shader = material_override.effective(values).get('native_shader') or ''
        if not shader:
            shader = layer_shader(item)
        changes = []
        for name in shader_library.catalog():
            held = bool(item.PackageTest(SHADER_PACKAGE + name))
            if held and name != shader:
                changes.append((item.PackageRemove, name))
            elif not held and name == shader:
                changes.append((item.PackageAdd, name))
        if not changes:
            return
        selected = _is_selected(item)
        for change, name in changes:
            change(SHADER_PACKAGE + name)
        if selected:
            _select_again(item)
    except Exception:
        pass


def is_marked(item):
    """Whether a material holds a package naming any shader."""
    from . import shader_library
    return any(item.PackageTest(SHADER_PACKAGE + name) for name in shader_library.catalog())


def _is_selected(item):
    try:
        import modo
        return any(chosen.id == item.id for chosen in modo.Scene().selected)
    except (AttributeError, LookupError, RuntimeError):
        return False


def _select_again(item):
    import lx
    lx.eval('select.item {%s} add' % item.id)


def same_value(a, b):
    """Whether a value entered is the one already held: equal, or numbers (alone or in a list) within a millionth of
    each other, as a field shows a stored 0.30000000000000004 as 0.3 and hands back 0.3 when Enter is pressed."""
    if isinstance(a, bool) or isinstance(b, bool):
        return a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b or abs(float(a) - float(b)) <= 1e-6 * max(1.0, abs(float(a)), abs(float(b)))
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(same_value(x, y) for x, y in zip(a, b))
    return a == b


def write(item, values):
    # Modo's diffuse follows a MoonRay material's main colour, in this same step (material_diffuse).
    try:
        from .material_diffuse import LINKED, on_new_output, to_diffuse
        values = on_new_output(item, values)
        if to_diffuse(item, values):
            values = dict(values, **{LINKED: True})
    except Exception:
        pass
    encoded = json.dumps(values, sort_keys=True, separators=(',', ':'))
    # The Render item's settings are its channels too (render_channels): those that differ are set, in this same step.
    channels_set = False
    if _is_render_item(item):
        try:
            channels_set = write_render_channels(item, values)
        except Exception as exc:
            try:
                import lx
                lx.out('MoonRay: the render settings channels were not set: %s' % exc)
            except Exception:
                pass
    # Settings written as they already are (a field entered at the value it shows, a form applied unchanged) are no
    # edit: nothing is written and nothing told, so realtime and MoonLightIPR do not start again for it.
    try:
        if item.readTag(TAG) == encoded:
            if channels_set:
                from .property_notifications import notify
                notify()
            return
    except (LookupError, RuntimeError):
        pass
    item.setTag(TAG, encoded)
    mark_shader(item, values)
    # A material whose graph displaces by an Ocean node: the meshes it is on show its sea in the viewport from now on.
    try:
        from .ocean_meshes import written
        written(item, values)
    except Exception:
        pass
    from .property_notifications import notify
    notify()


def selected_meshes():
    return [item for item in modo.Scene().selected if item.type == 'mesh']


def selected_geometry():
    return [item for item in modo.Scene().selected if item.type in ('mesh','meshInst','replicator')]


# The MoonRay import's mark on the scene's settings, beside modo_environment set to False: the environment turned off by it, not
# by the artist. Not a setting (scene_settings.DEFAULTS); choosing Use Modo Environments takes it away (scene_settings.put).
LEFT_OUT = 'modo_environment_left_out'


def environment_left_out():
    """Whether the scene's environment is off because the MoonRay import turned it off (LEFT_OUT)."""
    stored = scene_settings()
    return bool(stored.get(LEFT_OUT)) and not stored.get('modo_environment', True)


def scene_settings():
    """The Render item's settings: its tag, with its render settings channels over it (render_channels), as they are
    at the current time."""
    render = modo.Scene().renderItem
    stored = read(render)
    try:
        values, values_key = _recent_render_channels(render)
    except Exception:
        values = None
    if not values:
        return stored
    from . import render_channels
    try:
        text = render.readTag(TAG)
    except (LookupError, RuntimeError):
        text = None
    key = (text, values_key)
    held = _OVERLAID.get(key)
    if held is None:
        held = json.dumps(render_channels.overlay(stored, values))
        if len(_OVERLAID) > 64:
            _OVERLAID.clear()
        _OVERLAID[key] = held
    return json.loads(held)


# The render settings channels as last read: the Render item's form asks for the settings hundreds of times as it is
# drawn. Read again at another time, on another Render item, once a channel of the Render item has changed or a scene
# has been opened, closed or switched to (CHANGED, counted by lxserv/moonray_render_settings.py's listener: Render items
# of two scenes may have one identity), and after a quarter of a second, for a channel linked to
# another item's, whose change the listener does not see.
_RECENT = {}
CHANGED = [0]
RECENT_SECONDS = 0.25


def _recent_render_channels(render):
    """(values, a key for them) of the Render item's channels at the current time, read again as _RECENT says."""
    import time
    import lx
    from . import render_channels
    if not has_render_channels(render):
        return None, None
    moment = lx.service.Selection().GetTime()
    key = (render.id, moment, CHANGED[0])
    now = time.monotonic()
    if _RECENT.get('key') == key and now - _RECENT.get('at', 0.0) < RECENT_SECONDS:
        return _RECENT['values'], _RECENT['values_key']
    values = read_render_channels(render, moment)
    values_key = render_channels.key_of(None, values)[1] if values else None
    _RECENT.update(key=key, at=now, values=values, values_key=values_key)
    return values, values_key


# scene_settings()'s results, by the tag's text and the channels' values: each control of the Render item's form asks.
_OVERLAID = {}


def _is_render_item(item):
    try:
        return item.type == 'polyRender'
    except (AttributeError, LookupError, RuntimeError):
        return False


def has_render_channels(item):
    from .render_channels import PACKAGE
    try:
        return bool(item.internalItem.PackageTest(PACKAGE))
    except (AttributeError, LookupError, RuntimeError, TypeError):
        return False


def _render_indices(internal):
    """{key: (kind, index or (r, g, b) indices)} of the render settings channels on a Render item, looked up by name at
    each reading (a quarter of a millisecond for all of them).

    Never kept for a later reading. Until 2026-12-29 they were, by the item's identity and its number of channels; but the
    Render items of all scenes have one identity, and another renderer's plug-in (Octane, Cycles 4 Modo) puts its own
    channels before the kit's in one scene and after them in the next: the same number of channels, each in another
    place. The next scene's settings were then read from the other plug-in's channels (its environment off, its Presence
    bounces 0), and so were those of each scene after it until Modo was started again."""
    from . import render_channels
    held = {}
    for entry in render_channels.entries():
        name = render_channels.channel(entry)
        kind = render_channels.kind(entry)
        try:
            if kind == 'color':
                held[entry['key']] = (kind, tuple(internal.ChannelLookup(name + '.' + part) for part in 'RGB'))
            else:
                held[entry['key']] = (kind, internal.ChannelLookup(name))
        except LookupError:
            pass
    return held


def read_render_channels(item, time=None):
    """{key: value} of the Render item's render settings channels, evaluated at the time (the current time when None),
    so keys and links count; None where it has no such channels."""
    import lx
    if not has_render_channels(item):
        return None
    internal = item.internalItem
    if time is None:
        time = lx.service.Selection().GetTime()
    read = lx.object.ChannelRead(lx.object.Scene(internal.Context()).Channels(None, time))
    values = {}
    for key, (kind, index) in _render_indices(internal).items():
        try:
            if kind == 'color':
                values[key] = [float(read.Double(internal, part)) for part in index]
            elif kind == 'float':
                values[key] = float(read.Double(internal, index))
            elif kind == 'string':
                values[key] = read.String(internal, index) or ''
            elif kind == 'boolean':
                values[key] = bool(read.Integer(internal, index))
            else:
                values[key] = int(read.Integer(internal, index))
        except (LookupError, RuntimeError, TypeError, ValueError):
            pass
    return values


def _argument(value):
    if isinstance(value, bool):
        return '1' if value else '0'
    if isinstance(value, float):
        return repr(value)
    return '{%s}' % str(value).replace('{', '(').replace('}', ')')


def write_render_channels(item, values):
    """Set the Render item's render settings channels that differ from the settings values, as Modo's Channels
    viewport would (item.channel: a keyed channel gets its key at the current time). The package is added first where
    the item has none. Run inside a command, whose step they are. Whether any was set."""
    import lx
    from . import render_channels
    if not has_render_channels(item):
        item.internalItem.PackageAdd(render_channels.PACKAGE)
    current = read_render_channels(item) or {}
    changes = render_channels.changed_channels(current, values)
    entries = {entry['key']: entry for entry in render_channels.entries()}
    for key, value in changes.items():
        name = render_channels.channel(entries[key])
        if render_channels.kind(entries[key]) == 'color':
            for part, number in zip('RGB', value):
                lx.eval('item.channel {%s.%s} %s item:{%s}' % (name, part, repr(float(number)), item.id))
        else:
            lx.eval('item.channel {%s} %s item:{%s}' % (name, _argument(value), item.id))
    if changes:
        CHANGED[0] += 1
    return bool(changes)


def _set_render_channels(item):
    """[(channel's name, its value when not set, whether it is text)] of the Render item's render settings channels that are not at
    their defaults now, have keys or are linked to another channel. (A text channel starts empty, whatever its setting's
    default.)"""
    import lx
    from . import render_channels
    if not has_render_channels(item):
        return []
    internal, marks = item.internalItem, render_channels.defaults()
    scene = lx.object.Scene(internal.Context())
    read = lx.object.ChannelRead(scene.Channels(None, lx.service.Selection().GetTime()))
    edited = lx.object.ChannelRead(scene.Channels(lx.symbol.s_ACTIONLAYER_EDIT, 0.0))
    links = lx.object.ChannelGraph(scene.GraphLookup(lx.symbol.sGRAPH_CHANLINKS))

    def driven(index):
        if links.RevCount(internal, index):
            return True
        try:
            return edited.Envelope(internal, index) is not None
        except (LookupError, RuntimeError):
            return False
    found = []
    for key, (kind, index) in _render_indices(internal).items():
        name = render_channels.PREFIX + key
        if kind == 'string':
            if read.String(internal, index) or driven(index):
                found.append((name, '', True))
        elif kind == 'color':
            found += [(name + '.' + part, float(mark), False) for part, at, mark in zip('RGB', index, marks[key])
                      if not render_channels.same(read.Double(internal, at), mark) or driven(at)]
        elif driven(index) or not render_channels.same(read.Double(internal, index) if kind == 'float' else read.Integer(internal, index), marks[key]):
            found.append((name, marks[key], False))
    return found


def can_reset(item):
    """Whether reset_render_settings has anything to do."""
    from . import scene_settings
    stored = read(item)
    return scene_settings.reset(stored) != stored or bool(_set_render_channels(item))


# What the last reset did to a scene's light: (which scene, what is said of it, those settings as it left them); None for nothing.
RESET_LIGHT = None


def _this_scene():
    from .scene_watch import key
    return key(modo.Scene().scene)


def note_reset(before):
    """Keeps what a reset did to the light of the open scene (reset_light). before: all of its settings as they were."""
    global RESET_LIGHT
    from . import scene_settings as settings
    said, held = settings.reset_light(before, settings.complete(scene_settings()))
    RESET_LIGHT = (_this_scene(), said, held) if said else None


def reset_light(values):
    """What is said of a reset that made the open scene's picture lighter or darker, for as long as its settings (values) are as it left
    them; '' for nothing. An artist's scene came out washed out after a reset, its environment on again where the scene had been saved with
    it off, and looked for it in the view (the user, 2026-12-31: "it looks brighter after pressing reset render settings")."""
    if RESET_LIGHT is None:
        return ''
    from . import scene_settings as settings
    scene, said, held = RESET_LIGHT
    same = scene is not None and scene == _this_scene() and all(settings.get(values, entry) == held[entry['key']] for entry in settings.FIELDS if entry['key'] in held)
    return said if same else ''


def reset_render_settings(item):
    """Every setting the Render item's MoonRay form shows back to its default, as in a new scene (scene_settings.reset): those of
    its tag and its channels, with the keys on these and the links that drive them. With a render pass active, that pass's
    values and the scene's; the other passes keep theirs. Run inside a command, whose step it is."""
    import lx
    from . import scene_settings
    stored = read(item)
    for name, value, text in _set_render_channels(item):
        channel = item.channel(name)
        if channel.revCount:
            channel.disconnectInput()
        if not text:
            try:
                # Modo's Remove All: the value and the keys. (Refused where only a link was in the way.)
                lx.eval('!channel.clear channel:{%s:%s}' % (item.id, name))
                continue
            except RuntimeError:
                pass
        lx.eval('!item.channel {%s} %s item:{%s}' % (name, _argument(value), item.id))
    CHANGED[0] += 1
    kept = scene_settings.reset(stored)
    if kept != stored:
        write(item, kept)


def encode(values):
    return base64.urlsafe_b64encode(json.dumps(values).encode('utf-8')).decode('ascii')


def decode(value):
    result = json.loads(base64.urlsafe_b64decode(value.encode('ascii')).decode('utf-8'))
    if not isinstance(result, dict):
        raise ValueError('Settings must be an object')
    return result
