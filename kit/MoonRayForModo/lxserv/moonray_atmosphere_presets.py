# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""moonray.fog.preset, moonray.ice.preset, moonray.iridescent.preset and moonray.rain.preset: the atmospherics' Preset
popups, at the head of each one's own settings (moonray_modo.atmosphere_presets), as dwOcean's (moonray.ocean.preset).
Choosing a preset sets the selected items' settings at once (one undo); Custom leaves them as they are. The popup shows
the preset an item's settings still are, or Custom once they are changed."""
import os
import sys
# The kit's Python, for the presets read as this file loads (Modo loads the lxserv files by name, this one first).
package_root = os.path.join(os.path.dirname(os.path.dirname(__file__)), "python")
if package_root not in sys.path: sys.path.insert(0, package_root)
import lx
import lxifc
import lxu.command


class Popup(lxifc.UIValueHints):
    """A popup of (internal name, label) entries; the argument's value is the entry's index."""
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


def preset_command(cls):
    def selected():
        """The selected items of this class."""
        import modo
        from moonray_modo import entities
        return [item for item in modo.Scene().selected if entities.class_of(item) == cls]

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
            from moonray_modo import atmosphere_presets
            from moonray_modo.hint_cache import same
            entries = [('custom', 'Custom')] + [(name.lower().replace(' ', '_'), name) for name in atmosphere_presets.names(cls)]
            return same(Popup, entries)

        def basic_Enable(self, msg):
            return bool(selected())

        def cmd_Query(self, index, query):
            from moonray_modo import atmosphere_presets
            values = lx.object.ValueArray(query)
            names = atmosphere_presets.names(cls)
            for item in selected():
                name = atmosphere_presets.matching(cls, lambda channel, item=item: item.channel(channel).get())
                values.AddInt(1 + names.index(name) if name else 0)

        def basic_Execute(self, msg, flags):
            from moonray_modo import atmosphere_presets
            names = atmosphere_presets.names(cls)
            index = self.dyna_Int(0)
            if index == 0:
                return  # Custom: the settings as they are
            if not 1 <= index <= len(names):
                raise ValueError('No such preset')
            settings = atmosphere_presets.channels(cls, names[index - 1])
            for item in selected():
                for channel, value in settings:
                    item.channel(channel).set(value)

    return Preset


def _register():
    from moonray_modo import atmosphere_presets
    for cls, command in atmosphere_presets.COMMANDS.items():
        lx.bless(preset_command(cls), command)


_register()
