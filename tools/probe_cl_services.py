# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Lists the methods of Modo's command, undo and platform services (test-results/cl-export/services.txt)."""
import lx
out = []
for name in ('Command', 'Undo', 'Platform', 'Thread', 'Listener'):
    try:
        svc = getattr(lx.service, name)()
        out.append('%s: %s' % (name, ', '.join(m for m in dir(svc) if not m.startswith('_'))))
    except Exception as e:
        out.append('%s: %s' % (name, e))
open(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\cl-export\services.txt', 'w').write('\n'.join(out))
