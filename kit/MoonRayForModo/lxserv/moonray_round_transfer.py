# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""MoonRay > Transfer Modo Rounded Edges Values to MoonRay Meshes... (round_transfer.py): the dialog, and the transfer
itself as one undoable step (the geometry adapter's MR_round_edges_transfer, native-modo/round_transfer.cpp)."""
import lx
import lxu.command


class RoundEdgesTransferDialog(lxu.command.BasicCommand):
    """Asks whether to transfer Modo's materials' rounded edges to the MoonRay tab or remove them from it, for the
    selected meshes or all; does it (RoundEdgesTransfer) and shows the summary."""
    def cmd_Flags(self):
        return lx.symbol.fCMD_UI

    def basic_Enable(self, msg):
        return True

    def basic_Execute(self, msg, flags):
        from moonray_modo import round_transfer
        round_transfer.dialog()


class RoundEdgesTransfer(lxu.command.BasicCommand):
    """mode 1: Modo's materials' Rounded Edge Width, Angle and Same Surface Only written to the MoonRay tab of each mesh
    they are on; 2: the rounded edges taken off the MoonRay tab. selected 1: the selected meshes only. One undoable
    step; the summary in round_transfer.LAST_REPORT and the Event Log."""
    def __init__(self):
        super().__init__()
        self.dyna_Add('mode', lx.symbol.sTYPE_INTEGER)
        self.dyna_Add('selected', lx.symbol.sTYPE_INTEGER)
        self.basic_SetFlags(1, lx.symbol.fCMDARG_OPTIONAL)

    def cmd_Flags(self):
        return lx.symbol.fCMD_MODEL | lx.symbol.fCMD_UNDO

    def basic_Enable(self, msg):
        return True

    def basic_Execute(self, msg, flags):
        from moonray_modo import round_transfer
        mode = self.dyna_Int(0)
        if mode not in (round_transfer.TRANSFER, round_transfer.REMOVE):
            raise ValueError('mode is 1 (transfer from materials) or 2 (remove from the MoonRay tab)')
        selected = bool(self.dyna_Int(1)) if self.dyna_IsSet(1) else False
        round_transfer.execute(mode, selected)


lx.bless(RoundEdgesTransferDialog, 'moonray.roundEdges.transferDialog')
lx.bless(RoundEdgesTransfer, 'moonray.roundEdges.transfer')
