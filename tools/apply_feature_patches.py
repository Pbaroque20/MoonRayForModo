# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Apply the feature patches in patches/native-windows/features to OpenMoonRay's source before a build.

Each MoonRay Source Override added from 2026-12-18 on is kept as a patch file of its own (the user, 2026-12-18: "i think
it's a bad idea messing with the source like that, they should be patches"), named in features/series.json with the
repository it applies to, rather than a script that edits the source tree. This applies each one with git apply where
it is not applied yet, leaves it where it is, and stops where it neither applies nor is already there.

apply_feature_patches.py [--check]   (--check: say what would be done, change nothing)"""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FEATURES = ROOT / 'patches/native-windows/features'


def git(repo, *args):
    return subprocess.run(['git', '-C', str(repo), *args], capture_output=True, text=True)


def main():
    check = '--check' in sys.argv[1:]
    series = json.loads((FEATURES / 'series.json').read_text(encoding='utf-8'))
    failed = False
    for entry in series['patches']:
        patch, repo = (FEATURES / entry['patch']).resolve(), ROOT / entry['repo']
        if git(repo, 'apply', '-R', '--check', str(patch)).returncode == 0:
            print('already applied: %s' % entry['patch'])
            continue
        if git(repo, 'apply', '--check', str(patch)).returncode != 0:
            print('DOES NOT APPLY: %s (%s)' % (entry['patch'], entry['repo']))
            failed = True
            continue
        if check:
            print('would apply: %s' % entry['patch'])
            continue
        done = git(repo, 'apply', str(patch))
        if done.returncode:
            print('FAILED: %s: %s' % (entry['patch'], done.stderr.strip()))
            failed = True
        else:
            print('applied: %s' % entry['patch'])
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
