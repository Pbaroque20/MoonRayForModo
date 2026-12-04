# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The preview window says nothing of a drag it could not follow (the user, 2026-12-03: remove the "Drag not followed"
indication); the Render Log's drag line still tells of it. Source check."""
import re
import unittest
from pathlib import Path

PANEL = Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/python/moonray_modo/panel.py'


class NoDragUnfollowedNotice(unittest.TestCase):
    def test_the_notice_is_never_given(self):
        text = PANEL.read_text(encoding='utf-8')
        self.assertIsNone(re.search(r'self\._drag_unfollowed_notice\(', text))
        self.assertIn('self._drag_unfollowed=False\n', text.replace('\r\n', '\n'))


if __name__ == '__main__':
    unittest.main()
