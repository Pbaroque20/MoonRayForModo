# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The persistent session's small files (view, draft, drain, hold, important, command), put in place as wholes."""
from pathlib import Path


def swap_in(staged,target,tries=40):
    """staged put in target's place at once (a file the running session reads as a whole). Windows refuses the swap while
    the session has target open, for the moment it reads it: a tester, 2026-12-16, mid-drag in XPU2 RT, "[WinError 5]
    Access is denied: view.tmp -> view.txt", and the preview stopped. Tried again for a moment (10 ms at a time, about
    0.4 s in all) before the error stands."""
    import time
    for attempt in range(tries):
        try:
            Path(staged).replace(target)
            return
        except PermissionError:
            if attempt==tries-1:raise
            time.sleep(0.01)
