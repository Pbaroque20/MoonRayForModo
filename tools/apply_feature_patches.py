# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Apply OpenMoonRay's patches for the native Windows build to its source before a build: each repository's base patch
(the Windows build itself, sources.json's "patch") and then the feature patches in patches/native-windows/features, in
series.json's order. Each change of the kit's own is a patch of its own (the user, 2026-12-18: "i think it's a bad idea
messing with the source like that, they should be patches"; the older ones split from the base by
tools/split_native_patches.py).

The patches follow one another, each made on top of those before it, so a patch's own lines cannot tell whether a tree
has it. Instead a clean copy of the repository's commit is patched step by step, and the step at which it is the tree
says which patches the tree has; the ones after it are applied to the tree. A tree that is none of those steps (a change
in no patch, or a patch changed since) is left as it is, and the files where it differs from all of them are named.

apply_feature_patches.py [--check | --verify]   (--check: say what would be done, change nothing; --verify: change
nothing, and fail unless every tree has all of its patches)"""
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PATCHES = ROOT / 'patches/native-windows'
FEATURES = PATCHES / 'features'


def remove(path):
    """A folder deleted with what is in it, git's read-only object files too (Windows will not delete those as they are)."""
    def unlock(function, name, *_):
        os.chmod(name, stat.S_IWRITE)
        function(name)
    if Path(path).exists():
        try:
            shutil.rmtree(str(path), onexc=unlock)
        except TypeError:
            shutil.rmtree(str(path), onerror=unlock)


def git(repo, *args):
    return subprocess.run(['git', '-C', str(repo), *args], capture_output=True, text=True)


def steps():
    """Each repository with patches: its path and its patches in the order they apply."""
    sources = json.loads((PATCHES / 'sources.json').read_text(encoding='utf-8'))['repositories']
    series = json.loads((FEATURES / 'series.json').read_text(encoding='utf-8'))['patches']
    found = []
    for name, entry in sources.items():
        chain = [ROOT / entry['patch']] if entry.get('patch') else []
        chain += [FEATURES / e['patch'] for e in series if e['repo'] == entry['path']]
        if chain:
            found.append((name, ROOT / entry['path'], chain))
    named = {entry['path'] for entry in sources.values()}
    for e in series:
        if e['repo'] not in named:
            raise SystemExit('%s: its repository %s is not in sources.json' % (e['patch'], e['repo']))
    return found


def changes(repo):
    """A checkout's changed and new files, as text with Unix line ends: {path: text}."""
    listed = git(repo, 'diff', '--name-only', 'HEAD').stdout.splitlines()
    listed += git(repo, 'ls-files', '--others', '--exclude-standard').stdout.splitlines()
    out = {}
    for path in filter(None, listed):
        full = repo / path
        out[path] = full.read_bytes().decode('utf-8', 'surrogateescape').replace('\r\n', '\n') if full.is_file() else None
    return out


def clean_copy(repo, work):
    clean = work / repo.name
    remove(clean)
    subprocess.run(['git', '-c', 'core.autocrlf=false', 'clone', '-q', '--no-checkout', str(repo), str(clean)], check=True)
    subprocess.run(['git', '-C', str(clean), '-c', 'core.autocrlf=false', 'checkout', '-q', git(repo, 'rev-parse', 'HEAD').stdout.strip()],
                   check=True)
    return clean


def put(clean, patch):
    done = git(clean, 'apply', '--whitespace=nowarn', str(patch.resolve()))
    if done.returncode:
        raise SystemExit('%s does not apply on top of the patches before it: %s' % (patch.name, done.stderr.strip()[:300]))


def where(repo, chain, work):
    """How many of a repository's patches its tree has (None: it is none of the steps), and the files where it differs
    from the last step. A tree with all of them is told at once; only one without is followed step by step."""
    tree = changes(repo)
    clean = clean_copy(repo, work)
    for patch in chain:
        put(clean, patch)
    last = changes(clean)
    if last == tree:
        return len(chain), []
    differ = sorted(p for p in set(tree) | set(last) if tree.get(p) != last.get(p))
    if not tree:
        return 0, differ
    clean = clean_copy(repo, work)
    for index, patch in enumerate(chain[:-1]):
        put(clean, patch)
        if changes(clean) == tree:
            return index + 1, differ
    return None, differ


def main():
    verify = '--verify' in sys.argv[1:]
    check = verify or '--check' in sys.argv[1:]
    failed = False
    work = Path(tempfile.mkdtemp(prefix='apply-patches-'))
    try:
        for name, repo, chain in steps():
            if not repo.is_dir():
                print('%s: no source at %s' % (name, repo.relative_to(ROOT)))
                continue
            at, differ = where(repo, chain, work)
            if at is None:
                print('%s: THE TREE IS NONE OF ITS %d PATCHES\' STEPS; left as it is. Differs from all of them in:' % (name, len(chain)))
                for path in differ[:20]:
                    print('  ' + path)
                failed = True
                continue
            rest = chain[at:]
            if not rest:
                print('%s: all %d patches in' % (name, len(chain)))
                continue
            if check:
                print('%s: %d of %d patches in; %s %s' % (name, at, len(chain), 'LACKS' if verify else 'would apply',
                                                          ', '.join(p.name for p in rest)))
                failed = failed or verify
                continue
            for patch in rest:
                done = git(repo, 'apply', '--whitespace=nowarn', str(patch.resolve()))
                if done.returncode:
                    print('%s: FAILED: %s: %s' % (name, patch.name, done.stderr.strip()[:300]))
                    failed = True
                    break
                print('%s: applied %s' % (name, patch.name))
    finally:
        remove(work)
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
