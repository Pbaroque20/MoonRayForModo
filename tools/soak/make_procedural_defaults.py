# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Make kit/.../procedural_defaults.py from the effect check's results (test-results/soak/trace/effect.txt): each
procedural kind the plugin draws, each channel its reader reads, with Modo's default (as Modo's own pictures recorded it
where they did, else the reader's). The MoonShine graph's procedural nodes start from these (procedural_nodes).

    python tools/soak/effect_check.py > test-results/soak/trace/effect.txt
    python tools/soak/make_procedural_defaults.py"""
import re
from collections import OrderedDict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def main():
    table = OrderedDict()
    for line in (ROOT / 'test-results/soak/trace/effect.txt').read_text(encoding='utf-8').splitlines():
        m = re.match(r'(\S+) \| (\S+) \| .*\(Modo default (.*)\)$', line)
        if not m or m.group(2) == '-':
            continue
        kind, channel, raw = m.groups()
        try:
            value = float(raw)
        except ValueError:
            value = raw
        table.setdefault(kind, OrderedDict())[channel] = value
    lines = ['"""Modo\'s default of each channel the plugin reads of each procedural kind, in the order its reader reads them',
             '(made by tools/soak/make_procedural_defaults.py from the effect check). The MoonShine graph\'s procedural nodes',
             'start from these (procedural_nodes)."""', '', 'DEFAULTS = {']
    for kind, channels in table.items():
        lines.append('    %r: {%s},' % (kind, ', '.join('%r: %r' % (k, v) for k, v in channels.items())))
    lines.append('}')
    target = ROOT / 'kit/MoonRayForModo/python/moonray_modo/procedural_defaults.py'
    target.write_text('\n'.join(lines) + '\n', encoding='utf-8', newline='\n')
    print('%d kinds' % len(table))


if __name__ == '__main__':
    main()
