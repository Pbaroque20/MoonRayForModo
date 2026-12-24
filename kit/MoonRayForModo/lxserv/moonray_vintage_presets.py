# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""moonray.lens.preset, moonray.glass.preset and moonray.film.preset: dwVintageCamera's Preset popup and dwVintageFilter's
two, each at the head of the settings it sets (moonray_modo.vintage_presets), as dwOcean's (moonray.ocean.preset) and the
atmospherics'. Choosing a preset sets the selected items' settings at once (one undo); Custom leaves them as they are. The
popup shows the preset an item's settings still are, or Custom once they are changed; each preset's tooltip says what it
is."""
import os
import sys
# The kit's Python, for the presets read as this file loads (Modo loads the lxserv files by name).
package_root = os.path.join(os.path.dirname(os.path.dirname(__file__)), "python")
if package_root not in sys.path: sys.path.insert(0, package_root)
import lx
import lxifc
import lxu.command


class Popup(lxifc.UIValueHints):
    """A popup of (internal name, label, tooltip) entries; the argument's value is the entry's index."""
    def __init__(self, entries):
        self._entries = entries

    def uiv_Flags(self):
        return lx.symbol.fVALHINT_POPUPS

    def uiv_PopCount(self):
        return len(self._entries)

    def uiv_PopUserName(self, index):
        return self._entries[index][1]

    def uiv_PopInternalName(self, index):
        return self._entries[index][0]

    def uiv_PopToolTip(self, index):
        return self._entries[index][2]


def preset_command(kind):
    def selected():
        """The selected items this popup is for."""
        import modo
        from moonray_modo import entities, vintage_presets
        return [item for item in modo.Scene().selected if entities.class_of(item) == vintage_presets.CLASSES[kind]]

    class Preset(lxu.command.BasicCommand):
        def __init__(self):
            super().__init__()
            self.dyna_Add('preset', lx.symbol.sTYPE_INTEGER)
            self.basic_SetFlags(0, lx.symbol.fCMDARG_QUERY)

        def cmd_Flags(self):
            return lx.symbol.fCMD_MODEL | lx.symbol.fCMD_UNDO

        def cmd_NotifyAddClient(self, argidx, client):
            if not getattr(self, '_notifications', None):
                self._notifications = lxu.command.NotifierHost()
                # The value, the enabled state and the list follow the selection.
                self._notifications.add('select.event', 'item +vdt')
            self._notifications.add_client(client)

        def cmd_NotifyRemoveClient(self, client):
            if getattr(self, '_notifications', None):
                self._notifications.rem_client(client)

        def arg_UIValueHints(self, index):
            from moonray_modo import vintage_presets
            from moonray_modo.hint_cache import same
            entries = [('custom', 'Custom', 'The settings as they are')]
            for name in vintage_presets.names(kind):
                entries.append((vintage_presets.internal(name), name, vintage_presets.described(kind, name)))
            return same(Popup, entries)

        def basic_Enable(self, msg):
            return bool(selected())

        def cmd_Query(self, index, query):
            from moonray_modo import vintage_presets
            values = lx.object.ValueArray(query)
            names = vintage_presets.names(kind)
            for item in selected():
                name = vintage_presets.matching(kind, lambda channel, item=item: item.channel(channel).get())
                values.AddInt(1 + names.index(name) if name else 0)

        def basic_Execute(self, msg, flags):
            from moonray_modo import vintage_presets
            names = vintage_presets.names(kind)
            index = self.dyna_Int(0)
            if index == 0:
                return  # Custom: the settings as they are
            if not 1 <= index <= len(names):
                raise ValueError('No such preset')
            settings = vintage_presets.channels(kind, names[index - 1])
            for item in selected():
                for channel, value in settings:
                    item.channel(channel).set(value)

    return Preset


def _register():
    from moonray_modo import vintage_presets
    for kind, command in vintage_presets.COMMANDS.items():
        lx.bless(preset_command(kind), command)


_register()
