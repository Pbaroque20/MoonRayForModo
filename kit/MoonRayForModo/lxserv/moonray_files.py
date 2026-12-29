# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Installed Files (System > Preferences > MoonRay): whether the kit's files are those it was installed with, and the check of them
(moonray_modo.install_audit). Asked for by the user on 2026-12-28: "a function in system prefs for moonray where the user can do a
file audit to check if there's any stale files in the installed kit"."""
import os
import sys
package_root = os.path.join(os.path.dirname(os.path.dirname(__file__)), "python")
if package_root not in sys.path: sys.path.insert(0, package_root)
import lx
import lxifc
import lxu.command
from moonray_modo.property_notifications import Followed

NOTIFIER = 'moonray.files'


class FilesNotifier(lxifc.Notifier):
    clients = {}
    def noti_Name(self): return NOTIFIER
    def noti_SetArgs(self, args): pass
    def noti_Args(self): return ''
    def noti_AddClient(self, event): self.clients[event.__peekobj__()] = event
    def noti_RemoveClient(self, event): self.clients.pop(event.__peekobj__(), None)


# Its table of Modo's events emptied as Modo quits, while Python still stands (quit_release).
from moonray_modo import quit_release
quit_release.forget(FilesNotifier.clients.clear)


def _notify():
    for event in list(FilesNotifier.clients.values()):
        try: lx.object.CommandEvent(event).Event(lx.symbol.fCMDNOTIFY_CHANGE_ALL)
        except (RuntimeError, LookupError): pass


class State(Followed, lxu.command.BasicCommand):
    """What the last check found, in a few words (read only)."""
    WATCHED = ((NOTIFIER, ''),)
    def __init__(self):
        super().__init__()
        self.dyna_Add('value', lx.symbol.sTYPE_STRING)
        self.basic_SetFlags(0, lx.symbol.fCMDARG_QUERY)
    def cmd_Flags(self): return lx.symbol.fCMD_UI
    def basic_Enable(self, msg): return True
    def cmd_Query(self, index, query):
        from moonray_modo import install_audit
        from moonray_modo.preferences import Preferences
        lx.object.ValueArray(query).AddString(install_audit.line(Preferences().get('runtime')))
    def basic_Execute(self, msg, flags): pass


class Check(lxu.command.BasicCommand):
    """Every file of the installed kit gone through, in a window that names what is stale, missing or left over, and takes away what
    older versions left behind."""
    def cmd_Flags(self): return lx.symbol.fCMD_UI
    def basic_Enable(self, msg): return True
    def basic_Execute(self, msg, flags):
        if lx.service.Platform().IsHeadless():
            lx.throw(lx.symbol.e_CMD_DISABLED)
        from PySide2 import QtWidgets
        from moonray_modo import about
        about.check_files(QtWidgets.QApplication.activeWindow())
        _notify()


lx.bless(FilesNotifier, NOTIFIER)
lx.bless(State, 'moonray.files.state')
lx.bless(Check, 'moonray.files.check')
