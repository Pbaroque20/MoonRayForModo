# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""moonray.ocean.preset: dwOcean's Preset popup, at the head of its Ocean settings (moonray_modo.ocean_presets). Choosing
a preset sets the selected dwOcean items' sea settings at once (one undo); Custom leaves them as they are. The popup
shows the preset an item's settings still are, or Custom once they are changed."""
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


def oceans():
    """The dwOcean items selected."""
    import modo
    from moonray_modo import entities, ocean_presets
    return [item for item in modo.Scene().selected if entities.class_of(item) == ocean_presets.CLASS]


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
        from moonray_modo import ocean_presets
        from moonray_modo.hint_cache import same
        entries = [('custom', 'Custom')] + [(name.lower().replace(' ', '_'), name) for name in ocean_presets.names()]
        return same(Popup, entries)

    def basic_Enable(self, msg):
        return bool(oceans())

    def cmd_Query(self, index, query):
        from moonray_modo import ocean_presets
        values = lx.object.ValueArray(query)
        names = ocean_presets.names()
        for item in oceans():
            name = ocean_presets.matching(lambda channel, item=item: item.channel(channel).get())
            values.AddInt(1 + names.index(name) if name else 0)

    def basic_Execute(self, msg, flags):
        from moonray_modo import ocean_presets
        names = ocean_presets.names()
        index = self.dyna_Int(0)
        if index == 0:
            return  # Custom: the settings as they are
        if not 1 <= index <= len(names):
            raise ValueError('No such ocean preset')
        settings = ocean_presets.channels(names[index - 1])
        for item in oceans():
            for channel, value in settings:
                item.channel(channel).set(value)


lx.bless(Preset, 'moonray.ocean.preset')
