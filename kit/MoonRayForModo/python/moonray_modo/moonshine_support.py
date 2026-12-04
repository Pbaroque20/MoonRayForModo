# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""What each engine draws of a MoonShine graph, node by node and input by input, as the End-to-End Property Wiring Audit
traced it (moonshine_support.json, made by tools/soak/make_moonshine_support.py). The graph editor marks what the
engine chosen under View > Show Support For does not draw; nothing here changes a graph."""
import json
from pathlib import Path

ENGINES = (('moonray', 'MoonRay'), ('xpu2', 'XPU2'), ('moonlightipr', 'MoonLightIPR'))
NAMES = dict(ENGINES)
_TABLE = None


def table():
    global _TABLE
    if _TABLE is None:
        try:
            _TABLE = json.loads((Path(__file__).with_name('moonshine_support.json')).read_text(encoding='utf-8'))
        except (OSError, ValueError):
            _TABLE = {'nodes': {}, 'inputs': {}}
    return _TABLE


def node(kind, engine):
    """(state, reason) of a node of this kind in that engine: state '' where it is drawn, else 'not shown' or
    'falls back'."""
    held = table().get('nodes', {}).get(kind, {}).get(engine)
    return (held[0], held[1]) if held else ('', '')


def port(kind, key, engine):
    """(state, reason) of an input of a node of this kind in that engine, as node()."""
    held = table().get('inputs', {}).get(kind, {}).get(key, {}).get(engine)
    return (held[0], held[1]) if held else ('', '')


def words(state, reason, engine, what):
    """A tooltip: what the engine does with it."""
    name = NAMES.get(engine, engine)
    if state == 'falls back':
        return reason or '%s falls back to MoonRay for this %s' % (name, what)
    return '%s does not draw this %s: it renders as if it were not there%s' % (name, what, ' (%s)' % reason if reason else '')
