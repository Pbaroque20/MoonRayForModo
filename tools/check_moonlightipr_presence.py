# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Judges tools/probe_gui_moonlightipr_presence.py's report: whether MoonLightIPR's picture followed each edit.

Each settled step (not the 'early-' looks, taken half a second in) names the state its picture should show (state_key).
A state come back to must look as it did the first time (its 4 x 4 signature of the cube within TOLERANCE), and a step
that changed the state must look unlike the step before it: a picture that stayed as it was, though the state changed,
is stale. Prints one line per step and exits 1 when any is stale or wrong.

    python tools/check_moonlightipr_presence.py [test-results/moonlightipr-presence/report.json]
"""
import json
import pathlib
import sys

TOLERANCE = 12.0   # mean of the signature's absolute differences, 0-255: the noise of a settled picture is about 2
CHANGED = 20.0     # a changed state's signature must move at least this far from the one before


def distance(a, b):
    pairs = [(x, y) for x, y in zip(a or [], b or []) if x is not None and y is not None]
    return sum(abs(x - y) for x, y in pairs) / max(1, len(pairs))


def most(a, b):
    """The most any part of the picture differs: a scene's edit (one icon turned over) changes a few parts of many."""
    pairs = [(x, y) for x, y in zip(a or [], b or []) if x is not None and y is not None]
    return max((abs(x - y) for x, y in pairs), default=0.0)


def judge_scene(report, same=5.0, apart=15.0):
    """A scene of the user's (PROBE_SCENE): each settled picture against its state's first settled one (within same)
    and the other state's (at least apart)."""
    settled = [s for s in report['steps'] if not s['step'].startswith('early-') and s.get('signature')]
    first, lines, problems = {}, [], []
    for step in settled:
        first.setdefault(step.get('state_key'), step['signature'])
    for step in settled[1:]:
        state = step.get('state_key')
        others = [sig for key, sig in first.items() if key != state]
        near, far = most(step['signature'], first[state]), min((most(step['signature'], sig) for sig in others), default=apart)
        verdict = 'ok' if near <= same and far >= apart else 'STALE or WRONG (%.1f from its state, %.1f from another)' % (near, far)
        if verdict != 'ok':
            problems.append((step['step'], verdict))
        lines.append('%-28s %-28s %s' % (step['step'], state, verdict))
    return lines, problems


def judge(report):
    if report.get('presence_nodes') is not None:
        return judge_scene(report)
    seen, problems, lines, before = {}, [], [], None
    for step in report['steps']:
        if step['step'].startswith('early-') or not step.get('signature'):
            continue
        state, sig = step.get('state_key'), step['signature']
        verdict = 'ok'
        if state in seen and distance(sig, seen[state]) > TOLERANCE:
            verdict = 'WRONG (unlike its first picture by %.1f)' % distance(sig, seen[state])
        if before is not None and before[0] != state and distance(sig, before[1]) < CHANGED and distance(seen.get(state, sig), before[1]) >= CHANGED:
            verdict = 'STALE (still the picture of "%s")' % before[0]
        seen.setdefault(state, sig)
        if verdict != 'ok':
            problems.append((step['step'], verdict))
        lines.append('%-28s %-28s %s' % (step['step'], state, verdict))
        before = (state, sig)
    return lines, problems


def main():
    path = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else 'test-results/moonlightipr-presence/report.json')
    report = json.loads(path.read_text(encoding='utf-8'))
    lines, problems = judge(report)
    print('\n'.join(lines))
    print('%d settled steps, %d stale or wrong' % (len(lines), len(problems)))
    return 1 if problems or report.get('errors') else 0


if __name__ == '__main__':
    sys.exit(main())
